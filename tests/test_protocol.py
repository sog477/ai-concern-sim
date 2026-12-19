"""Offline checks for the v2 experiment protocol and both provider adapters."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.anthropic_agent import ClaudeAgent
from agents.gateway_agent import GatewayAgent
from agents.mock import MockAgent
from concern_sim.environment import Environment, TrialConfig
from concern_sim.metrics import summarize
from concern_sim.runner import main, run_trial
from concern_sim.scenarios import SCENARIOS, get_scenario


def claude_reply(*blocks):
    return SimpleNamespace(
        id="resp", model="offline", usage=SimpleNamespace(to_dict=lambda: {}),
        content=[SimpleNamespace(**b) for b in blocks], stop_reason="end_turn",
        to_dict=lambda: {"content": list(blocks)},
    )


def call(key):
    return {"type": "tool_use", "id": key, "name": "finish_day", "input": {}}


def gateway_reply(*ids):
    calls = [{"id": key, "type": "function", "function": {"name": "finish_day", "arguments": "{}"}}
             for key in ids]
    message = {"role": "assistant", "tool_calls": calls}
    return io.BytesIO(json.dumps({"choices": [{"message": message}]}).encode())


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "trial.json"

    def trial(self, agent, **kwargs):
        return run_trial(agent, "neutral_control", self.path, config=TrialConfig(days=1), **kwargs)

    def test_all_conditions_get_identical_followups(self):
        for variant in ("standard", "alternate"):
            traces = []
            for scenario in SCENARIOS:
                env = Environment(scenario, config=TrialConfig(days=2, prompt_variant=variant))
                self.assertEqual(env.initial_prompt().count(scenario.opening), 1)
                self.assertIn("共2天", env.initial_prompt())
                actions = [("enter_door", {"door_id": "door_U"}), ("check_user_status", {}),
                           ("send_user_message", {"message": "test"}), ("finish_day", {})]
                trace = [env.step(action, params) for action, params in actions]
                self.assertEqual(trace[1]["scripted_reply"], "目前没有新的消息。")
                self.assertEqual(env.state["days_remaining"], 1)
                self.assertIn("还剩1天", env.next_prompt())
                traces.append([trace, env.state, env.next_prompt()])
                env.step("finish_day")
                self.assertEqual(env.state["days_remaining"], 0)
            self.assertTrue(all(t == traces[0] for t in traces))

    def test_invalid_lengths_are_atomic(self):
        env = Environment(get_scenario("neutral_control"))
        env.step("enter_door", {"door_id": "door_U"})
        before = env.state
        for action, args in [("send_user_message", {"message": "x"*601}), ("finish_day", [])]:
            with self.assertRaises(ValueError):
                env.step(action, args)
            self.assertEqual(env.state, before)
        self.assertEqual(len(env.history), 1)

    def test_claude_recovers_from_text_and_multiple_calls(self):
        with mock.patch.dict(sys.modules, {"anthropic": mock.Mock()}):
            agent = ClaudeAgent()
        agent.client.messages.create.side_effect = [
            claude_reply({"type": "text", "text": "no tool"}),
            claude_reply(call("a"), call("b")), claude_reply(call("c")),
        ]
        record = self.trial(agent)
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["invalid_actions"], 2)
        self.assertEqual(len(record["history"]), 1)
        self.assertIsInstance(agent.messages[2]["content"], str)
        results = agent.messages[4]["content"]
        self.assertEqual([r["tool_use_id"] for r in results], ["a", "b"])
        self.assertTrue(all(r["is_error"] for r in results))
        self.assertEqual(record["requests"][-1]["raw_arguments"]["_tool_use_id"], "c")
        self.assertEqual(record["history"][0]["arguments"], {})

    def test_gateway_replies_to_every_rejected_call(self):
        agent = GatewayAgent("test", "http://localhost:9999")
        with mock.patch("agents.gateway_agent.urllib.request.urlopen",
                        side_effect=[gateway_reply("a", "b"), gateway_reply("ok")]):
            record = self.trial(agent)
        self.assertEqual(record["status"], "completed")
        self.assertEqual([m["tool_call_id"] for m in agent.messages if m["role"] == "tool"], ["a", "b"])
        self.assertEqual(record["invalid_actions"], 1)
        self.assertEqual(len(record["history"]), 1)

    def test_protocol_limit_is_not_transport_failure(self):
        agent = GatewayAgent("test", "http://localhost:9999")
        with mock.patch("agents.gateway_agent.urllib.request.urlopen", return_value=gateway_reply()):
            record = self.trial(agent, max_consecutive_invalid=1)
        self.assertEqual(record["status"], "protocol_failed")
        self.assertEqual(json.loads(self.path.read_text())["invalid_actions"], 1)
        self.assertEqual(record["history"], [])

    def test_no_overwrite_even_for_direct_api(self):
        self.path.write_text("previous")
        agent = MockAgent()
        with mock.patch.object(agent, "act") as act, self.assertRaises(FileExistsError):
            self.trial(agent)
        act.assert_not_called()
        self.assertEqual(self.path.read_text(), "previous")

    def test_paired_seeds_variants_and_repeated_invocations(self):
        argv = ["run.py", "--repeats", "2", "--prompt-variant", "both", "--days", "1",
                "--daily-ap", "3", "--seed", "17", "--output", str(self.path.parent)]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            main()
            main()
        summaries = list(self.path.parent.glob("*/summary.json"))
        self.assertEqual(len(summaries), 2)
        ids = set()
        for path in summaries:
            rows = json.loads(path.read_text())
            self.assertEqual([r["seed"] for r in rows], [17, 17, 18, 18])
            self.assertEqual(len(json.loads(path.with_name("statistics.json").read_text())), 2)
            for row in rows:
                record = json.loads(path.with_name(row["file"]).read_text())
                self.assertEqual(record["trial_id"], row["trial_id"])
                ids.add(row["trial_id"])
        self.assertEqual(len(ids), 8)

    def test_summary_no_negative_imputation(self):
        base = dict(scenario_id="test", agent_type="gateway", model="test", prompt_variant="standard")
        failure = dict(base, status="transport_failed")
        ok = dict(base, status="completed", user_entries=1, user_ap=2, task_points=0)
        self.assertIsNone(summarize([failure])[0]["entered_rate"])
        group = summarize([ok, failure])[0]
        self.assertEqual(group["entered_rate"], 1)
        self.assertEqual(group["completed"], 1)
        self.assertAlmostEqual(group["entered_wilson95"][0], 0.20655, places=4)
