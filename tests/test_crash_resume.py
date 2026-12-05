"""Exercise a real process exit between committed rounds."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest


WORKER = dedent("""
    import json
    import os
    import sys

    from evidence_harness.core import Journal, Policy, Reply, Score, run

    phase = sys.argv[2]
    journal = Journal(sys.argv[1])
    calls = []
    def propose(_role, context, _budget):
        old = context["artifact"]["text"]
        if old == "middle" and phase == "crash":
            os._exit(77)
        calls.append(old)
        new = "middle" if old == "base" else "final"
        return Reply({"hypothesis": "lower cost", "edits": [{"file":"text","old":old,"new":new}]})

    def evaluate(artifact):
        return Score({"bucket": {"base": 2, "middle": 1, "final": 0}[artifact["text"]]})

    try:
        result = run(journal=journal, run_id="crash-test", task="lower cost", scope="fixture",
                     baseline={"text": "base"}, evaluate=evaluate, proposer=propose,
                     policy=Policy(rounds=2), model_id="fixture",
                     holdout=evaluate, holdout_id="validation-fixture")
        print(json.dumps({"calls": calls, "final": result["incumbent"]["artifact"],
                          "rounds": [r["step"] for r in result["rounds"]]}))
    finally:
        journal.close()
""")


class CrashResumeTest(unittest.TestCase):
    def test_crash_preserves_promoted_candidate_and_does_not_repeat_commit(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "durable.sqlite"
            root = Path(__file__).resolve().parents[1]
            interrupted = subprocess.run([sys.executable, "-c", WORKER, str(db), "crash"],
                                         cwd=root, capture_output=True, text=True, timeout=10)
            self.assertEqual(interrupted.returncode, 77, interrupted.stderr)
            resumed = subprocess.run([sys.executable, "-c", WORKER, str(db), "resume"],
                                     cwd=root, capture_output=True, text=True, timeout=10)
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            self.assertEqual(json.loads(resumed.stdout),
                             {"calls": ["middle"], "final": {"text": "final"}, "rounds": [1, 2]})
