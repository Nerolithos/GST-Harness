[English](README.md) | [简体中文](README.zh-CN.md)

# GST Harness

**An agent harness for problems with a judge and a score.**

Give GST a baseline and a grader. The **Student** proposes a patch, the **Teacher** reviews when configured, and the **Genius** evaluates the result. Every accepted change has an audit trail. Every protected score bucket gets a veto by default.

[When to use it](#when-to-use-gst) · [Quick start](#try-it) · [How it works](#how-it-works) · [Evaluation](#evaluation) · [Codex skill](skills/gst-harness/SKILL.md)

## When to use GST

Use GST when you can supply a baseline, a repeatable judge, and a clear direction of improvement. The candidate can be a solver, a configuration, or a ruleset.

| Scenario | What Genius measures |
| --- | --- |
| Solver or optimization leaderboard | Official score or a local approximation, plus feasibility and per-scenario regressions |
| Programming problem with reference answers | Passed cases or numeric error against reference outputs, with hard checks for invalid output |
| Model, configuration, or ruleset tuning | A fixed metric on labeled examples, with separate validation and final test splits |

Teacher helps choose the next experiment. The judge determines whether it wins. For open-ended tasks with subjective outcomes, define a repeatable rubric and grader first. When using a local approximation of an online judge, report the local score as a proxy and verify selected candidates on the real leaderboard.

## Try it

Run two complete tasks with reference proposers. Python 3.10+, no API key, no paid tokens.

```sh
git clone https://github.com/Nerolithos/GST-Harness.git
cd GST-Harness
python3 -m evals.offline
python3 -m evals.replay --summary
```

The first command runs the same editing and acceptance loop on **routing** (cost **9 → 4**) and **text normalization** (errors **2.5 → 0**). The replay exercises failure cases and review scheduling with scripted responses.

For a live example, set `DASHSCOPE_API_KEY` in your environment, or edit the [sample config](examples/normalization/harness.json) for your OpenAI-compatible endpoint. An editable install via `python3 -m pip install -e .` provides `gst-harness`.

```sh
python3 -m evidence_harness.cli run examples/normalization/harness.json --id normalize
python3 -m evidence_harness.cli inspect --id normalize
```

## How it works

```mermaid
flowchart LR
    A[Baseline or incumbent] --> S[Student proposes a patch]
    T[Teacher reviews when configured] --> S
    S --> G[Genius runs your evaluator]
    G --> J[SQLite experiment journal]
    G -->|valid, lower cost, protected buckets pass| A
    J -->|BM25, affected buckets, measured gain| S
```

- **Catch regressions that a mean hides.** Exact-match edits apply as a batch. The evaluator decides what counts as valid, and GST checks the mean and each bucket before accepting the patch.
- **Use memory grounded in scores.** Retrieved notes carry a candidate hash and measured bucket deltas. Experiment evidence stays scoped to the task and evaluator inputs.
- **Control review cost.** Choose `off`, `self`, `independent`, or `adaptive`. Self-review and independent review give you matched call budgets for role comparisons. Adaptive review triggers after two rounds without promotion.
- **Resume with the evidence intact.** SQLite stores the artifact, parent, scores, usage, and outcome of each round. Rerun the same configuration and ID to continue after the last committed round. The iteration limit is not part of the run identity, so raising `rounds` and rerunning extends a finished run. Use one process per run ID.

### Bring your own grader

Supply a JSON config like the [minimal example](examples/normalization/harness.json). Point `files` at the editable text bundle and set `evaluator.argv` to a trusted command. The command reads an artifact bundle from stdin and writes one JSON score to stdout.

```json
{"buckets":{"common":3,"rare":0},"valid":true,"feedback":"Inspect the remaining common cases."}
```

Use fixed bucket names and lower-is-better metrics. List judge and dataset files under `evaluator.inputs` so GST scopes memory to their contents. Bump the scope when other evaluator dependencies change. Generated executable code needs an isolation boundary in the evaluator. The evaluator command itself runs with host privileges.

### Add a validation gate

Add a `holdout` object alongside `evaluator` with the same `argv`, `inputs`, and optional `timeout` fields. Use a separate input split. A candidate is evaluated there after passing the development gate. GST retains the incumbent if validation fails, a validation bucket worsens, or the validator fails to run. List all validation data and scripts under `holdout.inputs` to invalidate resumes if they change.

GST records detailed validation results in the local journal and final report. Prompts carry the decision only. Repeated promotion decisions still expose a signal, so reserve a third split for final reporting. Treat the journal as local experiment data if it contains private validation details.

### Configure a scored task

Genius accepts a deterministic numeric `objective` alongside diagnostic `buckets`. Return the leaderboard's cost directly, or negate a higher-is-better score. This value drives promotion, while `protected_buckets` selects the development buckets that may veto a candidate. Omit either field to keep the mean-cost and protect-every-bucket defaults. When configured, validation still protects its own objective and every validation bucket.

For example, an evaluator can return `{"objective": 85, "buckets": {"invalid": 0, "slow": 1}}` and set `"protected_buckets": ["invalid"]` in the run configuration. A slower candidate can be considered if it lowers the official penalty and remains valid.

Any lower cost counts as a gain by default. Set `policy.min_gain` to a relative floor such as `0.01` when the judge has measurement noise; candidates that improve less are recorded as `no_gain` and the incumbent stays. The floor is relative to the incumbent's cost, with a denominator of at least 1.

Set `json_edit_files` to opt selected artifacts into value-only JSON updates. GST preserves keys and scalar types, rejects duplicate updates, and leaves the other files read-only in this mode. Text workflows still use exact-match edits. Set `structured_outputs: true` on a proposer or reviewer whose endpoint supports JSON Schema over Chat Completions. This checks response shape at generation time. Genius still decides whether a candidate obeys the task and improves its score.

## Evaluation

| Check | Observed |
| --- | ---: |
| Block an average-score improvement that hurts one bucket | **12/12** scripted fixtures |
| Retrieve prior negative evidence and try the alternative | **12/12** scripted fixtures |
| Adaptive vs every-round independent review | **12 vs 36** review calls, same retained score in **12/12** scripted fixtures |
| Routing and normalization | **9 → 4** cost, **2.5 → 0** errors with reference proposers |

These are deterministic mechanism and integration checks. Live model quality and held-out generalization are separate measurements. The [paired model runner](evals/live.py) compares off, self, and independent review across two tasks and two seeds, with token and wall-time reporting. See [replay fixtures](evals/replay.py) and [reference task runs](evals/offline.py) for the workloads behind the table.

The [paired validation-gate assay](evals/holdout.py) uses the same two scripted proposals on both sides, with development, promotion validation, and final test inputs kept separate. Development errors reach zero in both arms. On the final test, normalization errors are **12 vs 0** and routing-policy errors are **18 vs 0**, summed over six fixtures per task, with the validation gate off vs on. Run it with `python3 -m evals.holdout`. It demonstrates a specific shortcut failure in a controlled setting. Live model gains and external benchmark results require separate measurements.

A separate [UCI Wine check](evals/results/wine-v1.json) compares the same fixed KNN search on 16 paired stratified splits of 178 real records. Each split separates fitting, development, promotion validation, and final test. This observed **4.17% macro test error in both arms** and **1 win / 14 ties / 1 loss** for the optional gate, despite seven validation rejections. Splits reuse the dataset, so the 16 results are descriptive. The gate enforces a validation policy, and its impact on final accuracy depends on the workload.

Reproduce with the Wine CSV shipped by [scikit-learn](https://github.com/scikit-learn/scikit-learn/blob/main/sklearn/datasets/data/wine_data.csv):

```sh
python3 -m evals.wine /path/to/wine_data.csv
```

A local Llama 3 8B rerun used the same three scored tasks, seed 11, and two rounds per arm. With value-only JSON updates and response schemas, self-review supplied usable advice on **6/6** calls, up from **0/6**. Normalization reached zero errors with review off and with self-review. Independent review reduced its normalization error from **2.5 to 1**, and still missed the target. Neither protocol solved the routing or rule-inference tasks in this comparison. These nine paired attempts measure a combined protocol change on one underlying model.

### Case study: a scored solver task

In the first Meituan hackathon (May–June 2026, 200+ teams), task 4 asked each team to build an agent that writes a delivery-dispatch solver: assign orders to couriers under a 10-second budget per case, keep every order covered, and minimize the penalized score. [MTASA](https://github.com/Nerolithos/MTASA) is the system that team shipped; it reached 716.84 online through many weeks of probing and submitting. GST was extracted from it.

This case study reruns the same judged task with a fraction of that machinery: one model, `deepseek-flash`, thinking enabled, no tools, no hand-written heuristics, and 15 rounds. The harness does nothing but edit, score and remember.

| | Baseline | 15 rounds, thinking |
| --- | ---: | ---: |
| Score (lower is better) | 1083.51 | **707.37** |
| Proposer tokens | 0 | 457,081 |
| Promoted rounds | – | 6 |

Four results stand out:

- **The loop carries the improvement.** A single model takes a greedy baseline from 1083.51 to 707.37, close to the best submissions in the event. The final solver spends its whole per-case budget rather than a handful of milliseconds.
- **The bucket gate earns its cost.** Four of the thinking run's ten scored edits lowered the mean and were still rejected because one case got worse. A mean-only loop would have kept them and shipped a solver that is better on nine cases and worse on one.
- **Every step is auditable.** The journal stores the artifact, score and usage of each round, so the final solver can be re-scored and checked for shortcuts: it imports only `time`, keeps the judge's dedup step, and touches no files, environment or network.
- **The gain is not fitted to the ten cases.** The final solver was re-scored on two bundles the loop never saw: a second fitted bundle, and `informs-seeds2.0`, which the team assembled from real 2025 dispatch snapshots ([Meituan INFORMS TSL](https://github.com/meituan/Meituan-INFORMS-TSL-Research-Challenge)) to match the 2026 case structure. It keeps its proportional gain — 729.55 from 1072.08 and 1028.09 from 1589.03, **−32%** and **−35%** against −34.5% in sample.

The [example write-up](examples/meituan/README.md) has the round-by-round tables, the rejected trade-offs, and the caveats that matter before reading these numbers as leaderboard results.

Run the test suite with `python3 -m unittest discover -s tests`. If you build your own grader, open an issue with the task contract and a reproducible fixture. Small graders that exercise a new failure mode make especially good contributions.

## Origin

GST stands for **Genius · Student · Teacher**. The idea came from [MTASA](https://github.com/Nerolithos/MTASA), a Meituan hackathon project where a coding agent improved a delivery solver against a deterministic judge. GST extracts that experiment loop, scoped memory, and optional review as a Python harness. Structured handoffs and evaluator separation were also informed by [Anthropic](https://www.anthropic.com/research/harness-design-long-running-apps) and [OpenAI](https://openai.com/index/harness-engineering/).

[MIT License](LICENSE).
