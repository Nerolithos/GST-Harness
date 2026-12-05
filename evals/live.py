"""Paired fixed-budget model evaluation. Run via python -m evals.live."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
import time

from evidence_harness.adapters import ChatModel
from evidence_harness.core import Journal, Policy, run
from .tasks import TASKS, judge


def trial(item):
    task, seed, arm = item
    prompt, fixture = TASKS[task]
    model = ChatModel(os.environ["HARNESS_ENDPOINT"], os.environ["HARNESS_MODEL"],
                      os.environ.get("HARNESS_KEY_ENV", "DASHSCOPE_API_KEY"), seed,
                      {"enable_thinking": False, "response_format": {"type": "json_object"}})
    start = time.monotonic()
    with TemporaryDirectory() as tmp:
        journal = Journal(Path(tmp) / "eval.sqlite")
        try:
            result = run(journal=journal, run_id="eval", task=prompt, scope=task,
                         baseline={"candidate.json": json.dumps(fixture)},
                         evaluate=lambda artifact: judge(task, artifact), proposer=model,
                         policy=Policy(rounds=2, review=arm, memory=False, max_output_tokens=700,
                                       review_tokens=250),
                         model_id=f"{model.model}:{seed}")
        finally:
            journal.close()
    return {"task": task, "seed": seed, "arm": arm,
            "baseline": result["baseline"]["cost"],
            "retained": result["incumbent"]["score"]["cost"],
            "total_tokens": sum(usage.get("total_tokens", 0)
                                for row in result["rounds"] for usage in row["usage"]),
            "seconds": round(time.monotonic() - start, 2), "rounds": result["rounds"]}


def main():
    key_env = os.environ.get("HARNESS_KEY_ENV", "DASHSCOPE_API_KEY")
    if not os.environ.get(key_env):
        raise SystemExit(f"Missing credential environment variable {key_env}")
    arms = ("off", "self", "independent")
    jobs = [(task, seed, arm) for task in TASKS for seed in (11, 47) for arm in arms]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(trial, jobs))
    aggregates = {task: {
        arm: {key: mean(row[key] for row in results if row["task"] == task and row["arm"] == arm)
              for key in ("baseline", "retained", "total_tokens", "seconds")}
        for arm in arms} for task in TASKS}
    print(json.dumps({"model": os.environ["HARNESS_MODEL"], "aggregates": aggregates,
                      "trials": results}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
