"""Trusted adapter from MTASA's Genius judge to the GST evaluator contract.

Usage: judge.py MTASA_ROOT [CASE_DIR] [MAX_CASE_SECONDS].
CASE_DIR is relative to MTASA_ROOT. Genius rewrites the solver's BUDGET_SEC to
MAX_CASE_SECONDS (MTASA's default is 25 s, about 2.5x the 10 s online budget).
The solver under test runs as a host subprocess of Genius without isolation.
"""
import contextlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

PENALTY = 10000.0

root = Path(sys.argv[1]).resolve()
cases = root / (sys.argv[2] if len(sys.argv) > 2 else "data/sample_10_cases")
names = sorted(path.stem for path in cases.glob("*.txt"))
if not names:
    sys.exit(f"no .txt cases in {cases}")
budget = {"max_case_seconds": float(sys.argv[3])} if len(sys.argv) > 3 else {}
source = json.load(sys.stdin)["artifact"]["solver.py"]

sys.path.insert(0, str(root))
from genius.genius_judge import run_judge  # noqa: E402

try:
    with TemporaryDirectory() as tmp, contextlib.redirect_stdout(sys.stderr):
        solver = Path(tmp) / "solver.py"
        solver.write_text(source, encoding="utf-8")
        report = run_judge(str(solver), str(cases), log_path=Path(tmp) / "genius.log")
    rows = {row["case_name"]: row for row in report["cases"]}
    if sorted(rows) != names:
        raise RuntimeError("judge reported a different case set")
    failed = [name for name in names if not rows[name]["valid"]]
    result = {
        "objective": report["average_score"],
        "buckets": {name: round(rows[name]["score"], 4) for name in names},
        "valid": not failed,
        "feedback": "\n".join(
            f"{name}: {rows[name]['score']:.2f} cov {rows[name]['covered']}/{rows[name]['total_tasks']} "
            f"{rows[name]['runtime_ms']}ms" + (f" INVALID {rows[name]['message'][:120]}" if name in failed else "")
            for name in names),
    }
except Exception as exc:  # preflight, smoke gate or judge failure: keep the bucket schema fixed
    result = {"objective": PENALTY, "buckets": dict.fromkeys(names, PENALTY), "valid": False,
              "feedback": f"rejected before scoring: {type(exc).__name__}: {str(exc)[:1200]}"}
print(json.dumps(result, ensure_ascii=False))
