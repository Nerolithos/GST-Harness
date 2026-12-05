# GST Harness

**An agent harness for changes you can score.**

Give GST a baseline and a grader. The **Student** proposes a patch, the **Teacher** reviews when configured, and the **Genius** evaluates the result. Every accepted change has an audit trail. Every protected score bucket gets a veto by default.

[Quick start](#try-it) · [How it works](#how-it-works) · [Evaluation](#evaluation) · [Codex skill](skills/gst-harness/SKILL.md)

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
- **Resume with the evidence intact.** SQLite stores the artifact, parent, scores, usage, and outcome of each round. Rerun the same configuration and ID to continue after the last committed round. Use one process per run ID.

### Bring your own grader

Supply a JSON config like the [minimal example](examples/normalization/harness.json). Point `files` at the editable text bundle and set `evaluator.argv` to a trusted command. The command reads an artifact bundle from stdin and writes one JSON score to stdout.

```json
{"buckets":{"common":3,"rare":0},"valid":true,"feedback":"Inspect the remaining common cases."}
```

Use fixed bucket names and lower-is-better metrics. List judge and dataset files under `evaluator.inputs` so GST scopes memory to their contents. Bump the scope when other evaluator dependencies change. Generated executable code needs an isolation boundary in the evaluator. The evaluator command itself runs with host privileges.

## Evaluation

| Check | Observed |
| --- | ---: |
| Block an average-score improvement that hurts one bucket | **12/12** scripted fixtures |
| Retrieve prior negative evidence and try the alternative | **12/12** scripted fixtures |
| Adaptive vs every-round independent review | **12 vs 36** review calls, same retained score in **12/12** scripted fixtures |
| Routing and normalization | **9 → 4** cost, **2.5 → 0** errors with reference proposers |

These are deterministic mechanism and integration checks. Live model quality and held-out generalization are separate measurements. The [paired model runner](evals/live.py) compares off, self, and independent review across two tasks and two seeds, with token and wall-time reporting. See [replay fixtures](evals/replay.py) and [reference task runs](evals/offline.py) for the workloads behind the table.

Run the test suite with `python3 -m unittest discover -s tests`. If you build your own grader, open an issue with the task contract and a reproducible fixture. Small graders that exercise a new failure mode make especially good contributions.

## Origin

GST stands for **Genius · Student · Teacher**. The idea came from [MTASA](https://github.com/Nerolithos/MTASA), a Meituan hackathon project where a coding agent improved a delivery solver against a deterministic judge. GST extracts that experiment loop, scoped memory, and optional review as a Python harness. Structured handoffs and evaluator separation were also informed by [Anthropic](https://www.anthropic.com/research/harness-design-long-running-apps) and [OpenAI](https://openai.com/index/harness-engineering/).

[MIT License](LICENSE).
