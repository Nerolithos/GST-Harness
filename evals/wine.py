"""Paired selection comparison on a real dataset, with a fixed KNN search."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from statistics import pstdev
from tempfile import TemporaryDirectory

from evidence_harness.core import Journal, Policy, Reply, Score, run

BASELINE = (11, True)
CANDIDATES = ((1, False), (3, False), (7, False), (1, True), (3, True),
              (5, True), (7, True), (9, True), (15, True), (21, True))


def stratified_splits(rows, seed):
    classes = defaultdict(list)
    for row in rows:
        classes[row[1]].append(row)
    rng = Random(seed)
    parts = [[], [], [], []]
    for group in classes.values():
        rng.shuffle(group)
        a, b, c = (len(group) * n // 10 for n in (5, 7, 8))
        for part, chunk in zip(parts, (group[:a], group[a:b], group[b:c], group[c:])):
            part.extend(chunk)
    return parts


def build_judge(train, examples):
    classes = sorted({label for _, label in train})
    scale = [pstdev(column) or 1 for column in zip(*(features for features, _ in train))]
    count = Counter(label for _, label in examples)

    def judge(artifact):
        k, standardize = json.loads(artifact["classifier.json"])
        weights = scale if standardize else [1] * len(scale)
        errors = Counter()
        for features, actual in examples:
            distances = [
                (sum(((left - right) / weight) ** 2
                     for left, right, weight in zip(features, other, weights)), label)
                for other, label in train
            ]
            votes = Counter(label for _, label in sorted(distances)[:k])
            predicted = min(votes, key=lambda label: (-votes[label], label))
            errors[actual] += predicted != actual
        return Score({str(label): errors[label] / count[label] for label in classes})

    return judge


def trial(journal, rows, seed, gated):
    train, dev, validation, test = stratified_splits(rows, seed)
    evaluate, validate, final = (build_judge(train, part) for part in (dev, validation, test))
    candidates = iter(CANDIDATES)

    def propose(_role, context, _budget):
        candidate = next(candidates)
        return Reply({"hypothesis": f"compare KNN configuration {candidate}", "edits": [
            {"file": "classifier.json", "old": context["artifact"]["classifier.json"],
             "new": json.dumps(candidate)}
        ]})

    result = run(journal=journal, run_id=f"{seed}-{gated}", task="select a KNN wine classifier",
                 scope=f"wine-{seed}", baseline={"classifier.json": json.dumps(BASELINE)}, evaluate=evaluate,
                 proposer=propose, policy=Policy(rounds=len(CANDIDATES), memory=False), model_id="fixed-grid",
                 holdout=validate if gated else None, holdout_id="validation-v1" if gated else None)
    incumbent = result["incumbent"]
    return {
        "seed": seed, "validation_gate": gated, "sizes": [len(part) for part in (train, dev, validation, test)],
        "selected": json.loads(incumbent["artifact"]["classifier.json"]),
        "development_error": incumbent["score"]["cost"],
        "test_error": final(incumbent["artifact"]).cost,
        "validation_rejections": sum(row["outcome"] == "holdout_rejected" for row in result["rounds"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="scikit-learn's packaged wine_data.csv")
    args = parser.parse_args()
    with args.csv.open(newline="") as stream:
        reader = csv.reader(stream)
        next(reader)
        rows = [(tuple(map(float, row[:-1])), int(row[-1])) for row in reader]
    if len(set(rows)) != 178 or {len(x) for x, _ in rows} != {13} or {y for _, y in rows} != {0, 1, 2}:
        parser.error("expected 178 distinct scikit-learn Wine samples with 13 features and three classes")
    with TemporaryDirectory() as directory:
        journal = Journal(Path(directory) / "wine.sqlite")
        try:
            results = [(trial(journal, rows, seed, False), trial(journal, rows, seed, True))
                       for seed in range(16)]
        finally:
            journal.close()
    delta = [after["test_error"] - before["test_error"] for before, after in results]
    report = {
        "dataset_sha256": sha256(args.csv.read_bytes()).hexdigest(),
        "metric": "macro-averaged per-class error",
        "pairs": len(results),
        "development_only_mean_test_error": sum(x["test_error"] for x, _ in results) / len(results),
        "validation_gate_mean_test_error": sum(y["test_error"] for _, y in results) / len(results),
        "validation_gate_wins_ties_losses": [sum(x < -1e-12 for x in delta), sum(abs(x) <= 1e-12 for x in delta),
                                              sum(x > 1e-12 for x in delta)],
        "validation_rejections": sum(y["validation_rejections"] for _, y in results),
        "trials": results,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
