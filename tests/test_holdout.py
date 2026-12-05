import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evidence_harness.core import Journal, Policy, Reply, Score, run
from evals.holdout import evaluate_trial


class HoldoutTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.journal = Journal(Path(tmp.name) / "test.sqlite")
        self.addCleanup(self.journal.close)
        self.contexts = []

    def run_task(self, holdout, choices, *, holdout_id="v1", rounds=2):
        sequence = iter(choices)

        def model(role, context, _budget):
            self.contexts.append(json.dumps(context))
            if role == "reviewer":
                return Reply({"advice": "check the development result"})
            return Reply({"hypothesis": "test alternate policy", "edits": [
                {"file": "artifact", "old": context["artifact"]["artifact"], "new": next(sequence)}
            ]})
        return run(journal=self.journal, run_id="trial", task="test task", scope="task-scope",
                   baseline={"artifact": "base"},
                   evaluate=lambda artifact: Score({"dev": 2 if artifact["artifact"] == "base" else 1}),
                   proposer=model, policy=Policy(rounds=rounds, review="independent"),
                   model_id="fixture", holdout=holdout, holdout_id=holdout_id)

    def test_gate_scores_remain_in_journal_only(self):
        def gate(artifact):
            value = {"base": 1, "shortcut": 2, "general": 0}[artifact["artifact"]]
            return Score({"private_bucket": value}, feedback="PRIVATE_EVALUATOR_FEEDBACK")

        result = self.run_task(gate, ["shortcut", "general"])
        self.assertEqual([row["outcome"] for row in result["rounds"]], ["holdout_rejected", "accepted"])
        self.assertEqual(result["incumbent"]["holdout"]["buckets"], {"private_bucket": 0})
        self.assertEqual(result["holdout_baseline"]["buckets"], {"private_bucket": 1})
        self.assertTrue(all("PRIVATE_EVALUATOR_FEEDBACK" not in item and "private_bucket" not in item
                            for item in self.contexts))

    def test_invalid_gate_candidate_is_not_promoted(self):
        result = self.run_task(
            lambda a: Score({"holdout": 1}, valid=a["artifact"] != "bad"), ["bad"], rounds=1)
        self.assertEqual(result["rounds"][0]["outcome"], "holdout_rejected")
        self.assertEqual(result["incumbent"]["artifact"], {"artifact": "base"})

    def test_version_change_refuses_resume_and_transient_error_allows_retry(self):
        failures = iter([True, False])

        def gate(artifact):
            if artifact["artifact"] != "base" and next(failures):
                raise RuntimeError("a private diagnostic")
            return Score({"reserved": 0})

        report = self.run_task(gate, ["good", "good"])
        self.assertEqual([step["outcome"] for step in report["rounds"]], ["holdout_error", "accepted"])
        self.assertTrue(all("private diagnostic" not in item for item in self.contexts))
        with self.assertRaisesRegex(ValueError, "different configuration"):
            self.run_task(gate, [], holdout_id="v2")

    def test_disjoint_final_test_for_both_tasks(self):
        for task in ("normalization", "routing_policy"):
            with self.subTest(task=task):
                plain = evaluate_trial(task, 0, gated=False, journal=self.journal)
                gated = evaluate_trial(task, 0, gated=True, journal=self.journal)
                self.assertEqual(plain["dev_errors"], gated["dev_errors"])
                self.assertGreater(plain["test_errors"], gated["test_errors"])
                self.assertEqual(gated["outcomes"], ["holdout_rejected", "accepted"])
