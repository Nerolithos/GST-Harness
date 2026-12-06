---
name: gst-harness
description: Use GST Harness to iterate on text artifacts when a repeatable evaluator can score candidates, including algorithm configs, structured rules, and small code experiments.
---

Before running a task, identify the editable files, the trusted evaluator command, and the score buckets that must be protected. If a metric can hide failure on a rare bucket, report that bucket separately. Use a versioned scope and list evaluator code and dataset files under `evaluator.inputs`.

Start with a valid baseline. The evaluator receives a JSON artifact bundle on stdin and returns `buckets`, `valid` and optional `feedback` on stdout. Buckets are fixed and lower is better. Test the evaluator on a known invalid artifact before allowing iterations.

Use `off` to establish a one-role baseline, `self` as the compute-matched control for `independent`, and `adaptive` when review should run only after stalls. Keep model, seed, task, initial artifact and iteration limit fixed when comparing roles. Compare the retained artifact, per-bucket changes and recorded tokens. Use held-out inputs before making generalization claims. When the judge is a fitted approximation, set `policy.min_gain` so sub-noise gains do not get promoted.

Inspect the SQLite journal with `python -m evidence_harness.cli inspect --db … --id …`. Resume with the same configuration and run ID. Continue to treat remembered hypotheses as claims. Read measured bucket deltas and the linked candidate before reusing a mechanism across tasks.

The evaluator is a trusted host process. For generated executable code, use an evaluator that runs candidates inside an isolation boundary supplied by the host. For wiring and reproduction commands, see the [repository README](../../README.md).
