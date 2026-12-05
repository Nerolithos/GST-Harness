"""Paired zero-token assay for a promotion gate with unseen inputs."""
import json
from pathlib import Path
from string import ascii_lowercase
from tempfile import TemporaryDirectory

from evidence_harness.core import Journal, Policy, Reply, Score, run


def workloads(seed):
    name = ascii_lowercase[seed]
    return {
        "normalization": (
            [(f"  {name}  ", name), (f"X-{seed}", f"x{seed}")],
            [("  HELD ", "held"), ("ok", "ok")],
            [("  FINAL ", "final"), ("good", "good")],
            lambda value: value.strip().lower().replace("-", ""),
        ),
        "routing_policy": (
            [(seed + 20, "overflow"), (seed + 12, "standard")],
            [(31, "overflow"), (1, "standard"), (2, "standard")],
            [(35, "overflow"), (10, "standard"), (11, "standard")],
            lambda value: "overflow" if value >= 20 else "standard",
        ),
    }


def evaluate_trial(task, seed, *, gated, journal):
    dev, validation, final, general = workloads(seed)[task]
    identity = (lambda value: value) if task == "normalization" else (lambda _: "standard")
    lookup = dict(dev)
    strategies = {"baseline": identity, "shortcut": lambda value: lookup.get(value, "unknown"),
                  "general": general}

    def score(artifact, rows):
        apply = strategies[artifact["policy"]]
        return Score({"errors": sum(apply(value) != expected for value, expected in rows)})

    proposals = iter(("shortcut", "general"))

    def propose(_role, ctx, _budget):
        choice = next(proposals)
        return Reply({"hypothesis": f"try {choice}", "edits": [
            {"file": "policy", "old": ctx["artifact"]["policy"], "new": choice}
        ]})

    result = run(journal=journal, run_id=f"{task}-{seed}-{gated}", task=task, scope=f"{task}-{seed}",
                 baseline={"policy": "baseline"}, evaluate=lambda artifact: score(artifact, dev),
                 proposer=propose, policy=Policy(rounds=2, memory=False), model_id="scripted",
                 holdout=(lambda artifact: score(artifact, validation)) if gated else None,
                 holdout_id="unseen-v1" if gated else None)
    chosen = result["incumbent"]["artifact"]
    return {"task": task, "seed": seed, "gate": gated, "retained": chosen["policy"],
            "dev_errors": result["incumbent"]["score"]["cost"],
            "test_errors": score(chosen, final).cost,
            "outcomes": [event["outcome"] for event in result["rounds"]]}


def main():
    with TemporaryDirectory() as tmp:
        journal = Journal(Path(tmp) / "paired.sqlite")
        try:
            trials = [evaluate_trial(task, seed, gated=gated, journal=journal)
                      for seed in range(6) for task in workloads(seed) for gated in (False, True)]
        finally:
            journal.close()
    summary = {}
    for task in workloads(0):
        rows = [trial for trial in trials if trial["task"] == task]
        summary[task] = {
            "pairs": len(rows) // 2,
            "dev_only_test_errors": sum(row["test_errors"] for row in rows if not row["gate"]),
            "gated_test_errors": sum(row["test_errors"] for row in rows if row["gate"]),
        }
    print(json.dumps({"method": "scripted paired proposals; disjoint development, validation and final test inputs per pair",
                      "summary": summary, "trials": trials}, indent=2))


if __name__ == "__main__":
    main()
