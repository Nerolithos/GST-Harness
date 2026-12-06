"""Integration checks for the Meituan example, skipped without an MTASA checkout."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "meituan"
MTASA = Path(os.environ.get("GST_MTASA_ROOT") or EXAMPLE.parents[1].parent / "MTASA").resolve()
BUCKETS = ["high_noise_seed601", "large_seed301", "large_seed302", "low_willingness_seed501",
           "medium_seed201", "medium_seed202", "medium_seed203", "scarce_couriers_seed401",
           "small_seed100", "tiny_seed42"]
AVAILABLE = (MTASA / "genius" / "genius_judge.py").is_file()


def score(source: str) -> dict:
    completed = subprocess.run(
        [sys.executable, "judge.py", str(MTASA)], cwd=EXAMPLE,
        input=json.dumps({"artifact": {"solver.py": source}}),
        capture_output=True, text=True, timeout=600, check=True)
    return json.loads(completed.stdout)


class MeituanExampleTest(unittest.TestCase):
    def test_configs_point_at_local_files(self):
        for name in ("harness.json", "harness.thinking.json"):
            config = json.loads((EXAMPLE / name).read_text())
            for path in config["files"] + config["evaluator"]["inputs"]:
                self.assertTrue((EXAMPLE / path).is_file(), f"{name}: missing {path}")
            self.assertEqual(config["evaluator"]["argv"][:2], ["python3", "judge.py"])

    @unittest.skipUnless(AVAILABLE, "set GST_MTASA_ROOT to an MTASA checkout")
    def test_reference_solver_matches_the_recorded_baseline(self):
        result = score((EXAMPLE / "solver.py").read_text())
        self.assertTrue(result["valid"])
        self.assertEqual(sorted(result["buckets"]), BUCKETS)
        self.assertAlmostEqual(result["objective"], 1083.5098, places=3)

    @unittest.skipUnless(AVAILABLE, "set GST_MTASA_ROOT to an MTASA checkout")
    def test_preflight_rejection_keeps_the_bucket_schema(self):
        source = (EXAMPLE / "solver.py").read_text().replace("import time", "import time\nimport os", 1)
        result = score(source)
        self.assertFalse(result["valid"])
        self.assertEqual(sorted(result["buckets"]), BUCKETS)
        self.assertEqual(result["objective"], 10000.0)
