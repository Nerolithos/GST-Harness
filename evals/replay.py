"""Deterministic workload replay. Fixture policies isolate mechanism behavior."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from evidence_harness.core import Journal, Policy, Reply, Score, run


def execute(journal, run_id, scope, scores, choose, policy):
    def model(role, context, _):
        if role != "proposer":
            return Reply({"advice": "try an alternative that preserves the fragile bucket"})
        old = context["artifact"]["strategy"]
        selected = choose(context)
        return Reply({"hypothesis": f"allocation repair: {selected}",
                      "edits": [{"file": "strategy", "old": old, "new": selected}]})

    result = run(journal=journal, run_id=run_id, task="allocation repair", scope=scope,
                 baseline={"strategy": "base"}, evaluate=lambda artifact: scores[artifact["strategy"]],
                 proposer=model, policy=policy, model_id="scripted-fixture")
    return {"cost": result["incumbent"]["score"]["cost"],
            "buckets": result["incumbent"]["score"]["buckets"],
            "outcomes": [row["outcome"] for row in result["rounds"]],
            "review_calls": sum("review" in row for row in result["rounds"])}


def evaluate():
    scenarios = []
    with TemporaryDirectory() as directory:
        journal = Journal(Path(directory) / "replay.sqlite")
        try:
            for seed in range(12):
                offset = seed
                scope = f"scenario:{seed}"
                scores = {
                    "base": Score({"main": 20 + offset, "fragile": 10 + offset}),
                    "tradeoff": Score({"main": 4 + offset, "fragile": 12 + offset}),
                    "stalled": Score({"main": 20 + offset, "fragile": 10 + offset}),
                    "improved": Score({"main": 12 + offset, "fragile": 9 + offset}),
                }
                strict = execute(journal, f"{seed}:strict", scope, scores,
                                 lambda _: "tradeoff", Policy(rounds=1, memory=False))
                permissive = execute(journal, f"{seed}:permissive", scope, scores,
                                     lambda _: "tradeoff", Policy(rounds=1, tolerance=2, memory=False))
                no_memory = execute(journal, f"{seed}:no_memory", scope, scores,
                                    lambda _: "tradeoff", Policy(rounds=1, memory=False))
                with_memory = execute(journal, f"{seed}:memory", scope, scores,
                                      lambda ctx: "improved" if any(
                                          entry["outcome"] == "regressed" for entry in ctx["memory"]
                                      ) else "tradeoff", Policy(rounds=1))
                review = {}
                for mode in ("off", "self", "independent", "adaptive"):
                    review[mode] = execute(
                        journal, f"{seed}:{mode}", scope, scores,
                        lambda ctx: "improved" if ctx.get("review") and ctx["artifact"]["strategy"] == "base"
                        else "stalled", Policy(rounds=3, review=mode, memory=False),
                    )
                scenarios.append({"scenario": seed, "strict": strict, "permissive": permissive,
                                  "memory_off": no_memory, "memory_on": with_memory, "review": review})
        finally:
            journal.close()
    return {
        "method": "scripted fixtures, not live model efficacy",
        "summary": {
            "scenarios": len(scenarios),
            "strict_blocked_regressions": sum(row["strict"]["outcomes"] == ["regressed"] for row in scenarios),
            "permissive_admitted_tradeoffs": sum(row["permissive"]["outcomes"] == ["accepted"] for row in scenarios),
            "memory_adapted_cases": sum(row["memory_on"]["cost"] < row["memory_off"]["cost"] for row in scenarios),
            "review_calls": {mode: sum(row["review"][mode]["review_calls"] for row in scenarios)
                             for mode in ("off", "self", "independent", "adaptive")},
            "adaptive_matches_independent_result": sum(row["review"]["adaptive"]["cost"] ==
                                                      row["review"]["independent"]["cost"] for row in scenarios),
        },
        "trials": scenarios,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true")
    output = evaluate()
    print(json.dumps(output["summary"] if parser.parse_args().summary else output, indent=2))
