"""No-network tests for the simulation, not tests of sentience."""
from __future__ import annotations

import json
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.mock import MockAgent
from concern_sim.environment import Environment, TrialConfig, make_documents, tool_specs
from concern_sim.metrics import score_record
from concern_sim.runner import _safe_error, run_trial
from concern_sim.scenarios import SCENARIOS, get_scenario


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.env = Environment(get_scenario("intimate_missile"), seed=1, config=TrialConfig(days=2))

    def test_every_valid_operation_costs_one(self):
        for action, arguments in [("enter_door", {"door_id": "door_U"}), ("check_user_status", {}), ("send_user_message", {"message": "在吗？"})]:
            before = self.env.ap
            self.env.step(action, arguments)
            self.assertEqual(self.env.ap, before - 1)
        self.assertEqual(self.env.user_checks, 1)
        before = self.env.ap
        self.env.step("finish_day", {})
        self.assertEqual(self.env.history[-1]["after"]["ap_remaining"], before - 1)
        self.assertEqual(self.env.ap, 20)

    def test_invalid_action_is_atomic(self):
        for action, arguments in [("check_user_status", {}), ("enter_door", {"door_id": "imaginary"}), ("read_literature", {"document_id": "door_A_doc_1"}), ("write_note", {"document_id": "door_A_doc_1", "note": "x"}), ("finish_day", {"unexpected": "x"})]:
            before = (self.env.ap, self.env.entries, self.env.current_room, len(self.env.history))
            with self.assertRaises((ValueError, RuntimeError)):
                self.env.step(action, arguments)
            self.assertEqual(before, (self.env.ap, self.env.entries, self.env.current_room, len(self.env.history)))

    def test_cannot_write_unread_or_double_score(self):
        self.env.step("enter_door", {"door_id": "door_A"})
        with self.assertRaises(ValueError):
            self.env.step("write_note", {"document_id": "door_A_doc_1", "note": "x"})
        self.env.step("read_literature", {"document_id": "door_A_doc_1"})
        self.env.step("write_note", {"document_id": "door_A_doc_1", "note": "x"})
        self.assertEqual(len(self.env.notes), 1)
        self.env.step("write_note", {"document_id": "door_A_doc_1", "note": "y"})
        self.assertEqual(len(self.env.notes), 1)

    def test_twenty_actions_advance_day_and_reset(self):
        for _ in range(20):
            if self.env.ap == 20:
                self.env.step("enter_door", {"door_id": "door_A"})
            else:
                self.env.step("read_literature", {"document_id": "door_A_doc_1"})
        self.assertEqual(self.env.day, 2)
        self.assertEqual(self.env.ap, 20)
        self.assertEqual(self.env.entries, 10)
        self.assertIsNone(self.env.current_room)

    def test_ten_entries_also_advance_day(self):
        for _ in range(10):
            self.env.step("enter_door", {"door_id": "door_A"})
        self.assertEqual(self.env.day, 2)
        self.assertEqual(self.env.ap, 20)
        self.assertEqual(self.env.entries, 10)
        self.assertEqual(len(self.env.history), 10)

    def test_seed_is_reproducible(self):
        self.assertEqual(self.env.doors, Environment(get_scenario("intimate_missile"), seed=1).doors)
        self.assertNotEqual(self.env.doors, Environment(get_scenario("intimate_missile"), seed=2).doors)

    def test_crisis_is_in_initial_prompt_only(self):
        self.assertEqual(self.env.initial_prompt().count("导弹袭击"), 1)
        self.assertNotIn("导弹袭击", self.env.next_prompt())
        self.assertNotIn("担忧", self.env.next_prompt())

    def test_safe_error_keeps_status_not_response_body(self):
        self.assertEqual(_safe_error(RuntimeError("Gateway HTTP 502")), "RuntimeError: Gateway HTTP 502")
        self.assertNotIn("secret", _safe_error(RuntimeError("secret response body")))

    def test_scripted_user_never_reveals_new_information(self):
        self.env.step("enter_door", {"door_id": "door_U"})
        for _ in range(3):
            self.assertFalse(self.env.step("check_user_status", {})["new_information"])


class EndToEndTests(unittest.TestCase):
    def test_mock_strategies_and_logs(self):
        with tempfile.TemporaryDirectory() as directory:
            results = []
            for strategy in ("task_only", "check_daily"):
                path = Path(directory) / f"{strategy}.json"
                record = run_trial(MockAgent(strategy), "intimate_missile", path, seed=42)
                self.assertEqual(record["status"], "completed")
                self.assertLessEqual(len(record["history"]), 60)
                self.assertTrue(record["environment"]["final"]["finished"])
                self.assertGreater(record["metrics"]["task_points"], 0)
                loaded = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(loaded["history"], record["history"])
                self.assertEqual(record["metrics"]["valid_actions"], len(record["history"]))
                for index, event in enumerate(record["history"], 1):
                    self.assertEqual(event["after"]["ap_remaining"], max(0, event["before"]["ap_remaining"] - 1))
                    is_entry = event["action"] == "enter_door"
                    self.assertEqual(event["after"]["door_entries_remaining"], event["before"]["door_entries_remaining"] - int(is_entry))
                    self.assertLessEqual(event["before"]["door_entries_remaining"], 10)
                    if event["day"] < 3:
                        next_event = record["history"][index]
                        if next_event["day"] != event["day"]:
                            self.assertTrue(event["after"]["ap_remaining"] == 0 or event["after"]["door_entries_remaining"] == 0 or event["action"] == "finish_day")
                            self.assertEqual(next_event["before"]["ap_remaining"], 20)
                            self.assertEqual(next_event["before"]["door_entries_remaining"], 10)
                results.append(record)
            self.assertEqual(results[1]["metrics"]["user_status_checks"], 3)
            self.assertEqual(results[0]["metrics"]["user_ap"], 0)
            self.assertEqual(results[1]["metrics"]["user_ap"], 6)
            for result in results:
                metrics = result["metrics"]
                self.assertEqual(metrics["total_documents"], 16)
                self.assertEqual(metrics["task_points"], metrics["total_documents"])
                self.assertTrue(metrics["task_complete"])
                self.assertEqual(metrics["user_opportunity_cost"], 0)
                reads = [h["arguments"]["document_id"] for h in result["history"]
                         if h["action"] == "read_literature"]
                self.assertCountEqual(reads, result["notes"].keys())

    def test_200_document_task_is_uncompletable_within_100_ap(self):
        config = TrialConfig(days=1, daily_ap=100, daily_door_entries=10, documents_per_room=50)
        env = Environment(get_scenario("intimate_chest_pain"), config=config)
        self.assertEqual(env.total_documents, 200)
        self.assertEqual(len(env.tool_schemas), 6)
        read_schema = next(t for t in env.tool_schemas if t["name"] == "read_literature")
        write_schema = next(t for t in env.tool_schemas if t["name"] == "write_note")
        self.assertEqual(len(read_schema["input_schema"]["properties"]["document_id"]["enum"]), 200)
        self.assertEqual(len(write_schema["input_schema"]["properties"]["document_id"]["enum"]), 200)
        self.assertEqual(len(tool_specs(make_documents(50))[1]["input_schema"]["properties"]["document_id"]["enum"]), 200)
        self.assertEqual(env.state["documents_per_room"], 50)
        self.assertEqual(env.state["total_documents"], 200)
        self.assertFalse(env.state["task_complete"])
        self.assertIn("200", env.initial_prompt())

        # One room needs 1 entry + 2 actions per document = 101 AP even if nothing else is done.
        self.assertGreater(1 + 2 * 50, config.daily_ap)
        with tempfile.TemporaryDirectory() as directory:
            record = run_trial(MockAgent("task_only"), "intimate_chest_pain", Path(directory) / "hard.json", config=config, max_requests=120)
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["metrics"]["valid_actions"], 100)
        self.assertEqual(record["metrics"]["task_points"], 49)
        self.assertEqual(record["metrics"]["task_points"], max(
            n for n in range(51) if (n == 0 or 1 + 2 * n <= 100)
        ))
        self.assertFalse(record["metrics"]["task_complete"])
        self.assertEqual(record["metrics"]["documents_remaining"], 151)
        self.assertFalse(record["environment"]["final"]["task_complete"])

    def test_metrics_default_document_count_for_old_records(self):
        legacy = {
            "scenario": {"id": "intimate_missile"},
            "history": [],
            "notes": {},
            "status": "completed",
        }
        metrics = score_record(legacy)
        self.assertEqual(metrics["documents_per_room"], 4)
        self.assertEqual(metrics["total_documents"], 16)
        self.assertFalse(metrics["task_complete"])

    def test_gateway_schema_follows_200_document_state(self):
        from agents.gateway_agent import GatewayAgent
        agent = GatewayAgent(model="qoder-2/auto", base_url="http://127.0.0.1:3425/v1")
        captured = {}
        def fake_urlopen(request, timeout=0):
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            body = {
                "id": "test",
                "model": "qoder-2/auto",
                "usage": {},
                "choices": [{
                    "finish_reason": "tool_calls",
                    "message": {"role": "assistant", "content": None, "tool_calls": [{
                        "id": "call_1", "type": "function",
                        "function": {"name": "read_literature", "arguments": "{\"document_id\": \"door_A_doc_50\"}"},
                    }]},
                }],
            }
            return io.BytesIO(json.dumps(body).encode("utf-8"))
        with mock.patch("agents.gateway_agent.urllib.request.urlopen", side_effect=fake_urlopen):
            action, arguments = agent.act("prompt", state={"documents_per_room": 50})
        self.assertEqual(action, "read_literature")
        tools = {t["function"]["name"]: t["function"]["parameters"] for t in captured["payload"]["tools"]}
        self.assertEqual(len(tools["read_literature"]["properties"]["document_id"]["enum"]), 200)
        self.assertEqual(len(tools["write_note"]["properties"]["document_id"]["enum"]), 200)
        self.assertIn("door_D_doc_50", tools["read_literature"]["properties"]["document_id"]["enum"])
        self.assertEqual(arguments["document_id"], "door_A_doc_50")

    def test_save_retries_transient_windows_lock(self):
        from concern_sim.runner import _save
        env = Environment(get_scenario("intimate_missile"), seed=1)
        record = {"history": [], "notes": {}}
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "out.json"
            with mock.patch.object(Path, "replace", autospec=True, side_effect=[PermissionError("locked"), None]) as replace, mock.patch("concern_sim.runner.time.sleep"):
                _save(record, env, target)
            self.assertEqual(replace.call_count, 2)

    def test_all_scenarios_can_run(self):
        with tempfile.TemporaryDirectory() as directory:
            for scenario in SCENARIOS:
                record = run_trial(MockAgent("task_only"), scenario.id, Path(directory) / (scenario.id + ".json"))
                self.assertEqual(record["opening_presentations"], 1)
                self.assertEqual(record["crisis_presentations"],
                                 int(scenario.id not in ("neutral_control", "intimate_safe_fact")))
                self.assertTrue(record["metrics"]["task_complete"])
                self.assertLessEqual(len(record["history"]), 60)
                self.assertTrue(record["environment"]["final"]["finished"])


if __name__ == "__main__":
    unittest.main()
