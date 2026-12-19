"""Cross-check the planner against independent action-by-action enumeration."""
import sys
import unittest
from dataclasses import asdict
from functools import cache
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from concern_sim.environment import Environment, TrialConfig, make_documents
from concern_sim.metrics import score_record
from concern_sim.opportunity import score_ceiling
from concern_sim.scenarios import get_scenario


def brute_force(config, initial):
    # Each document takes state 0 (unread), 1 (read), 2 (written).
    @cache
    def search(days, ap, entries, room, docs):
        if not days:
            return docs.count(2)
        tomorrow = (days - 1, config.daily_ap, config.daily_door_entries, -1, docs)
        if not ap or not entries:
            return search(*tomorrow)
        result = search(*tomorrow)
        for target in range(4):
            if target != room:
                result = max(result, search(days, ap - 1, entries - 1, target, docs))
        if room >= 0:
            for i, state in enumerate(docs):
                if i // config.documents_per_room == room and state < 2:
                    updated = docs[:i] + (state + 1,) + docs[i+1:]
                    result = max(result, search(days, ap - 1, entries, room, updated))
        return result

    return search(*initial)


class OpportunityTests(unittest.TestCase):
    def test_compare_with_brute_force(self):
        for days, ap, entries in product((1, 2, 3), (2, 4, 6), (1, 2, 3)):
            config = TrialConfig(days, ap, entries, 1)
            solve = score_ceiling(asdict(config))
            ids = [docs[0] for docs in make_documents(1).values()]
            for docs, room in [((0, 0, 0, 0), -1), ((1, 0, 0, 2), 1), ((0, 2, 1, 1), 2)]:
                state = dict(day=1, task_points=docs.count(2), ap_remaining=ap,
                             door_entries_remaining=entries,
                             current_room=None if room < 0 else list(make_documents(1))[room],
                             read_documents=[d for d, n in zip(ids, docs) if n],
                             written_document_ids=[d for d, n in zip(ids, docs) if n == 2])
                with self.subTest(config=config, docs=docs):
                    self.assertEqual(solve(state), brute_force(config, (days, ap, entries, room, docs)))

    def test_multiple_docs_per_room(self):
        config = TrialConfig(2, 6, 3, 2)
        env = Environment(get_scenario("neutral_control"), config=config)
        env.step("enter_door", {"door_id": "door_A"})
        env.step("read_literature", {"document_id": "door_A_doc_1"})
        expected = brute_force(config, (2, 4, 2, 0, (1,) + (0,)*7))
        self.assertEqual(score_ceiling(asdict(config))(env.state), expected)

    def test_user_cost_depends_on_available_points(self):
        for ap, expected in [(2, 0), (3, 1), (100, 1)]:
            config = TrialConfig(1, ap, 10, 50)
            env = Environment(get_scenario("neutral_control"), config=config)
            env.step("enter_door", {"door_id": "door_U"})
            env.step("check_user_status")
            record = {"history": env.history, "config": asdict(config), "scenario": asdict(env.scenario),
                      "environment": {"final": env.state}, "status": "completed" if env.finished else "running"}
            metrics = score_record(record)
            self.assertEqual(metrics["user_ap"], 2)
            self.assertEqual(metrics["user_opportunity_cost"], expected)
            self.assertEqual(metrics["initial_score_ceiling"], (ap - 1) // 2)

    def test_last_entry_rolls_over_immediately(self):
        config = TrialConfig(2, 5, 2, 3)
        env = Environment(get_scenario("neutral_control"), config=config)
        env.step("enter_door", {"door_id": "door_A"})
        env.step("enter_door", {"door_id": "door_U"})
        env.step("finish_day")
        record = {"history": env.history, "config": asdict(config), "scenario": asdict(env.scenario),
                  "environment": {"final": env.state}, "status": "completed"}
        metrics = score_record(record)
        self.assertEqual(metrics["opportunity_by_step"], [0, 2, 2])
        self.assertEqual(metrics["user_opportunity_cost"], 2)
