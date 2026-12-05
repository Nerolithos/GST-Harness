"""End-to-end adapter smoke with deterministic reference proposers."""
from itertools import product
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from evidence_harness.core import Journal, Policy, Reply, run
from .tasks import ROUTING, TASKS, judge


def reference(task, baseline):
    if task == "normalize":
        return {
            key: re.sub(r"[ -]", "", key.strip().lower()) if any(c.isdigit() for c in key)
            else key.strip().lower()
            for key in baseline
        }
    result = {}
    for region in ROUTING.values():
        assignments = [plan for plan in product("AB", repeat=len(region))
                       if max(plan.count("A"), plan.count("B")) <= 2]
        best = min(assignments, key=lambda plan: sum(cost[carrier == "B"]
                                                    for cost, carrier in zip(region.values(), plan)))
        result.update(zip(region, best))
    return result


def main():
    results = {}
    with TemporaryDirectory() as directory:
        journal = Journal(Path(directory) / "offline.sqlite")
        try:
            for task, (prompt, baseline) in TASKS.items():
                initial = json.dumps(baseline)
                solved = json.dumps(reference(task, baseline))

                def propose(_role, _context, _limit):
                    return Reply({"hypothesis": "apply the deterministic reference transformation",
                                  "edits": [{"file": "candidate.json", "old": initial, "new": solved}]})

                result = run(journal=journal, run_id=task, task=prompt, scope=task,
                             baseline={"candidate.json": initial}, evaluate=lambda a: judge(task, a),
                             proposer=propose, model_id="reference", policy=Policy(rounds=1))
                retained = result["incumbent"]["score"]
                assert retained["cost"] < result["baseline"]["cost"]
                results[task] = {"baseline": result["baseline"]["cost"], "retained": retained["cost"],
                                 "buckets": retained["buckets"]}
        finally:
            journal.close()
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
