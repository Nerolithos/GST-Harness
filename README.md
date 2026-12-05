# EvidenceHarness

EvidenceHarness takes a baseline artifact and a trusted evaluator and iterates on the artifact with a model. It adapts MTASA's Fool/Teacher/Genius split, exact text edits, per-bucket gates and BM25 experiment memory to tasks with an explicit score contract. The CLI and Python API support arbitrary named text bundles, including code, rules and configuration.

## Try it

Python 3.10+ and SQLite are enough for the runtime. From a checkout:

```sh
python3 -m unittest discover -s tests -v
python3 -m evals.replay --summary
python3 -m evals.offline
```

For a live CLI run, supply a credential through your environment and adjust the example endpoint and model as needed:

```sh
python3 -m evidence_harness.cli run examples/normalization/harness.json --id normalization
python3 -m evidence_harness.cli inspect --id normalization
```

An editable install also provides the `evidence-harness` command. The CLI writes a JSON report with the retained artifact and every round. Inputs are read from the config folder. SQLite defaults to `.state/experiments.sqlite`. A run ID resumes its committed rounds under the same configuration. Use a new ID for other parameters or another independent trial and use a separate database when benchmarking without shared memory.

A trusted evaluator command receives `{"artifact":{"candidate.json":"…"}}` as JSON on stdin. It emits a JSON object such as `{"buckets":{"common":3,"rare":0},"valid":true,"feedback":"…"}`. Buckets have fixed names and minimize cost. Include the judge script and versioned inputs in `evaluator.inputs` to isolate results and memory when their bytes change. Bump the explicit scope when other evaluator dependencies change. Command adapters use a deadline and a minimal child environment. The command itself runs with host privileges. Supply an external sandbox inside the evaluator if evaluating model-generated executable code. The model can only propose edits to the specified text bundle.

## How it works

- **Atomic edits and provenance.** Each search string must occur exactly once. A change lands in a draft as a batch. SQLite stores candidate hashes, parent hashes, text, scores, model usage and outcomes. An interrupted run resumes at the first uncommitted round. Use one process per run ID. Completed rounds survive crashes and an uncommitted model call may be repeated.
- **Deterministic promotion.** The default gate requires validity, a lower mean bucket cost and zero bucket regression. An optional absolute bucket tolerance is capped against both the baseline and incumbent, limiting cumulative drift. Rejected experiments stay inspectable.
- **Evidence-scoped memory.** BM25 ranks past hypotheses with affected-bucket overlap and measured relative gain. Only scored, valid experiments enter retrieval. Every record ties its hypothesis to measured deltas and a candidate hash. The same parameters can run with retrieval off for an ablation.
- **Budgeted review.** `off` makes one proposal call. `self` and `independent` allocate a review call with separate prompts and the same output cap. An independent reviewer can use the proposer model or a second model configuration. `adaptive` requests a review after two rounds without promotion. Each request starts fresh from a handoff containing the incumbent, evaluator feedback, three recent rounds and up to four memory entries.

## Evaluation

The deterministic replay runs twelve score fixtures. It injects known failures and checks the actual gate, retrieval path and reviewer scheduling.

| Mechanism | Observed replay behavior |
|---|---:|
| Default per-bucket gate | 12/12 average-score wins with a bucket regression blocked |
| Tolerance of two points | 12/12 of the deliberately allowed tradeoffs admitted |
| Retrieval with scripted proposer | 12/12 fixtures use prior negative evidence to choose the alternate candidate |
| Adaptive review after a stall | 12 calls vs 36 always-on, same retained score in 12/12 scripted fixtures |

The offline end-to-end smoke also runs two separate task adapters with deterministic reference proposers. Routing improves from 9 to 4, while text normalization improves from 2.5 to 0. These are task-wiring checks.

These fixtures test mechanics. The scripted chooser is deliberately responsive to evidence and review. Live model effect sizes require the separate paired benchmark, which covers routing and text normalization with two fixed seeds, the same per-role caps, and three review modes. The benchmark disables cross-run memory, counts recorded tokens and reports costs per task. The normalization task exposes the answer table and primarily checks the editing protocol. These are small sanity workloads with no held-out suite.

```sh
HARNESS_ENDPOINT=https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions \
HARNESS_MODEL=qwen-plus python3 -m evals.live
```

The live script defaults to the `DASHSCOPE_API_KEY` environment variable. Set `HARNESS_KEY_ENV` to use another variable name.

## Origins

MTASA supplied the core iteration and memory ideas. Structured handoffs and evaluator separation were informed by [Anthropic's harness design notes](https://www.anthropic.com/research/harness-design-long-running-apps) and [OpenAI's harness engineering write-up](https://openai.com/index/harness-engineering/). MIT attribution is retained from [MTASA](https://github.com/Nerolithos/MTASA/tree/d09a2f66f4d6bd82ba81b22d2af553e46cf1a999). The reusable [Codex skill](skills/evidence-harness/SKILL.md) ships with the repo.
