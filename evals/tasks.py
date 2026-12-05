"""Two small deterministic objectives over candidate data only."""
import json

from evidence_harness.core import Score

ROUTING = {
    "urban": {"R1": (1, 5), "R2": (2, 4), "R3": (4, 1)},
    "rural": {"R4": (1, 7), "R5": (5, 1), "R6": (2, 3)},
}
NORMALIZE = {
    "names": {"Alpha": "alpha", "beta ": "beta", " GAMMA": "gamma"},
    "codes": {"X-1": "x1", "Y 2": "y2", " Z-3 ": "z3"},
}
TASKS = {
    "routing": (
        "Assign route IDs R1–R6 to carrier A or B. Each region independently has capacity "
        "for at most two routes per carrier. Minimize costs. Cost pairs for A,B are "
        f"{ROUTING}. Preserve the one-line JSON object structure.",
        {f"R{i}": carrier for i, carrier in enumerate("BBAABB", 1)},
    ),
    "normalize": (
        "Produce a JSON lookup table for exactly these input strings, with the desired outputs "
        f"{NORMALIZE}. Case and whitespace are significant for keys. Cost is the count of "
        "wrong outputs in each bucket. Preserve the one-line JSON object structure.",
        {name: name.lower() for bucket in NORMALIZE.values() for name in bucket},
    ),
}


def judge(task: str, artifact: dict[str, str]) -> Score:
    bucket_spec = ROUTING if task == "routing" else NORMALIZE
    wanted = {name for group in bucket_spec.values() for name in group}

    def invalid(message):
        return Score(dict.fromkeys(bucket_spec, 100.0), False, message)

    try:
        values = json.loads(artifact["candidate.json"])
    except json.JSONDecodeError:
        return invalid("invalid JSON")
    if not isinstance(values, dict) or values.keys() != wanted:
        return invalid("required exact set of input IDs")
    metrics = {}
    for bucket, group in bucket_spec.items():
        if task == "routing":
            chosen = [values[route] for route in group]
            if any(code not in ("A", "B") for code in chosen) or max(chosen.count("A"), chosen.count("B")) > 2:
                return invalid(f"{bucket}: carrier or capacity violated")
            metrics[bucket] = sum(pair[values[route] == "B"] for route, pair in group.items())
        else:
            metrics[bucket] = sum(values[name] != expected for name, expected in group.items())
    return Score(metrics, feedback=f"Measured bucket costs: {metrics}")
