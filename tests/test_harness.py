import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from evidence_harness.adapters import CommandEvaluator
from evidence_harness.core import Journal, Policy, Reply, Score, apply_edits, run
from evidence_harness.memory import retrieve


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.journal = Journal(Path(self.tmp.name) / "test.sqlite")
        self.addCleanup(self.journal.close)
        self.seen = []

    def invoke(self, attempts, *, run_id="one", scope="dataset-a:v1", policy=None, reviewer=None):
        sequence = iter(attempts)

        def model(role, context, budget):
            self.seen.append((role, context, budget))
            if role != "proposer":
                return Reply({"advice": "check allocation"})
            name = next(sequence)
            return Reply({"hypothesis": "improve allocation", "edits": [
                {"file": "code", "old": context["artifact"]["code"], "new": name}
            ]})

        scores = {
            "base": Score({"a": 8, "b": 4}),
            "trade": Score({"a": 1, "b": 5}),
            "malformed": Score({"a": 1, "b": 1}, False),
            "foreign": Score({"x": 0}),
            "good": Score({"a": 3, "b": 4}),
            "best": Score({"a": 1, "b": 4}),
        }
        return run(journal=self.journal, run_id=run_id, task="improve allocation", scope=scope,
                   baseline={"code": "base"}, evaluate=lambda artifact: scores[artifact["code"]],
                   proposer=model, reviewer=reviewer, policy=policy or Policy(rounds=len(attempts)),
                   model_id="fixture")

    def test_gate_and_memory_provenance(self):
        result = self.invoke(["trade", "malformed", "foreign", "good", "trade"])
        self.assertEqual([step["outcome"] for step in result["rounds"]],
                         ["regressed", "invalid", "error", "accepted", "duplicate"])
        self.assertEqual(result["incumbent"]["artifact"]["code"], "good")
        evidence = self.journal.evidence("dataset-a:v1")
        self.assertEqual({entry["outcome"] for entry in evidence}, {"regressed", "accepted"})
        self.assertEqual(evidence[0]["bucket_deltas"], {"a": -5, "b": 0})

    def test_reopen_completed_run_without_model_calls(self):
        first = self.invoke(["good"])
        self.journal.close()
        self.journal = Journal(Path(self.tmp.name) / "test.sqlite")
        self.addCleanup(self.journal.close)
        self.seen.clear()
        self.assertEqual(self.invoke([], policy=Policy(rounds=1)), first)
        self.assertEqual(self.seen, [])
        with self.assertRaisesRegex(ValueError, "different configuration"):
            self.invoke([], scope="dataset-b:v1", policy=Policy(rounds=1))

    def test_reopen_after_committed_round(self):
        result = self.invoke(["good", "best"])
        with self.journal.conn:
            self.journal.conn.execute("DELETE FROM rounds WHERE run='one' AND step=2")
        self.seen.clear()
        resumed = self.invoke(["best"], policy=Policy(rounds=2))
        self.assertEqual(resumed, result)
        self.assertEqual(len(self.seen), 1)

    def test_min_gain_floor_rejects_small_improvements(self):
        result = self.invoke(["good"], policy=Policy(rounds=1, min_gain=0.5))
        self.assertEqual(result["rounds"][0]["outcome"], "no_gain")
        self.assertEqual(result["incumbent"]["artifact"]["code"], "base")
        with self.assertRaisesRegex(ValueError, "different configuration"):
            self.invoke([], policy=Policy(rounds=1, min_gain=0.4))

    def test_min_gain_below_the_improvement_still_promotes(self):
        result = self.invoke(["good"], policy=Policy(rounds=1, min_gain=0.4))
        self.assertEqual(result["rounds"][0]["outcome"], "accepted")
        self.assertEqual(result["incumbent"]["artifact"]["code"], "good")

    def test_rounds_can_be_extended_on_resume(self):
        first = self.invoke(["good"], policy=Policy(rounds=1))
        self.assertEqual(len(first["rounds"]), 1)
        extended = self.invoke(["best"], policy=Policy(rounds=2))
        self.assertEqual([step["outcome"] for step in extended["rounds"]], ["accepted", "accepted"])
        self.assertEqual(extended["incumbent"]["artifact"]["code"], "best")

    def test_adaptive_review_and_scope(self):
        self.invoke(["trade", "malformed", "good"], policy=Policy(rounds=3, review="adaptive"))
        self.assertEqual([role for role, _, _ in self.seen], ["proposer", "proposer", "reviewer", "proposer"])
        self.assertEqual(self.seen[-1][1]["review"], "check allocation")
        self.seen.clear()
        self.invoke(["good"], run_id="second")
        self.assertTrue(self.seen[0][1]["memory"])
        self.seen.clear()
        self.invoke(["good"], run_id="third", scope="dataset-b:v1")
        self.assertFalse(self.seen[0][1]["memory"])

    def test_failed_reviewer_does_not_block_proposal(self):
        def unavailable(*_):
            raise RuntimeError("unavailable")
        result = self.invoke(["good"], policy=Policy(rounds=1, review="independent"), reviewer=unavailable)
        self.assertEqual(result["incumbent"]["outcome"], "accepted")
        self.assertEqual(result["rounds"][0]["review_error"], "unavailable")

    def test_memory_ablation(self):
        self.invoke(["trade"])
        self.seen.clear()
        self.invoke(["good"], run_id="second", policy=Policy(rounds=1, memory=False))
        self.assertEqual(self.seen[0][1]["memory"], [])

    def test_edit_batch_has_no_partial_effect(self):
        base = {"a": "first", "b": "many many"}
        with self.assertRaisesRegex(ValueError, "non-unique"):
            apply_edits(base, {"edits": [{"file": "a", "old": "first", "new": "changed"},
                                        {"file": "b", "old": "many", "new": "once"}]})
        self.assertEqual(base["a"], "first")

    def test_bm25_scope_signals(self):
        rows = [{"hypothesis": "generic allocation", "buckets": ["a"], "relative_gain": 0},
                {"hypothesis": "scarce allocation", "buckets": ["b"], "relative_gain": 0}]
        self.assertEqual(retrieve(rows, "scarce", {"b"}, limit=1), rows[1:])

    def test_command_protocol(self):
        command = [sys.executable, "-c", "import json,sys; val=json.load(sys.stdin)['artifact']['a']; "
                   "print(json.dumps({'buckets': {'unit': int(val)}}))"]
        evaluator = CommandEvaluator(command, Path(self.tmp.name))
        self.assertEqual(evaluator({"a": "3"}).cost, 3)

    def test_nonfinite_scores_rejected(self):
        with self.assertRaises(ValueError):
            Score({"a": float("nan")})
