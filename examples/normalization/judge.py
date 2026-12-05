"""Trusted checker for a normalization lookup table."""
import json
import sys

artifact = json.load(sys.stdin)["artifact"]["candidate.json"]
expected = {"codes": {"AB 1": "ab1", " CD-2 ": "cd2"},
            "names": {"North": "north", " south ": "south"}}
try:
    value = json.loads(artifact)
except json.JSONDecodeError:
    value = None
valid = isinstance(value, dict) and value.keys() == {
    key for bucket in expected.values() for key in bucket
}
scores = {bucket: sum(not valid or value[key] != label for key, label in rows.items())
          for bucket, rows in expected.items()}
print(json.dumps({"buckets": scores, "valid": valid, "feedback": "Lowercase labels, strip outer spaces, and remove separators from codes."}))
