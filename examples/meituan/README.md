# Meituan AutoSolver: a scored task

GST was extracted from [MTASA](https://github.com/Nerolithos/MTASA), a Meituan hackathon system in which a coding agent improves a delivery solver against a deterministic judge. This example runs that loop directly: MTASA's own judge, its ten development cases, a 15-round budget, and a single model as the proposer. It is the repository's first task with a real evaluator, a real baseline, and model-written code.

The task is small on purpose. One file, one number, no tools. The starting point is the competition's greedy solver.

## The task

`solver.py` exposes `solve(input_text: str) -> list`. The input is a TSV with one candidate per row: a comma-separated task bundle, a courier id, a cost, and an acceptance probability. The output is a list of `(task_id_list, couriers)` rows, where `couriers` is a primary courier followed by optional backups. Each task and each courier may appear at most once in the whole output, backups included.

A row's expected cost is a chain: `T_k = w_k*s_k + (1-w_k)*T_(k+1)`, ending in a penalty of 100 for every uncovered task in the bundle. The judge averages that expectation over ascending and descending willingness order and over the ten cases. Lower is better.

`judge.py` writes the artifact to a temporary file and calls `genius.genius_judge.run_judge`. It returns the average as `objective`, one bucket per case, and a fixed 10000 penalty with `valid: false` when MTASA's preflight or smoke gate rejects the file. A rejected file keeps the same bucket names, so the evaluator schema never changes mid-run.

The two configs differ only in the proposer:

| | `harness.json` | `harness.thinking.json` |
| --- | --- | --- |
| Model | `deepseek-flash` | `deepseek-flash` |
| Thinking | disabled | enabled |
| Output budget | 8,000 tokens | 32,000 tokens |
| Review budget | 600 tokens | 8,000 tokens |

Both use 15 rounds, adaptive review, and memory.

## Run it

MTASA must sit next to this repository, because `evaluator.argv` points at `../../../MTASA`.

```sh
git clone https://github.com/Nerolithos/MTASA.git ../MTASA
export DEEPSEEK_API_KEY=...
python3 -m evidence_harness.cli run examples/meituan/harness.json --id meituan-nothink
python3 -m evidence_harness.cli inspect --id meituan-nothink
```

The runs in this directory were made against MTASA `7534095`. MTASA's judge rewrites the solver's `BUDGET_SEC = 10.0` line to a local budget, 25 s by default. The online limit is 10 s on Meituan's servers, which ran about 3× faster than this machine in our measurements; 25 s local is therefore roughly the online budget, slightly stricter. The generated solvers stop on their own timer well before the judge's limit, so 10 s and 25 s give identical scores. A fourth argument to `judge.py` changes the budget.

## Results

| | Baseline | 15 rounds, no thinking | 15 rounds, thinking |
| --- | ---: | ---: | ---: |
| Development score | 1083.51 | **883.91** | **707.37** |
| Proposer tokens | 0 | 137,709 | 457,081\* |
| Review calls | – | 8 | 4 |
| Promoted | – | 4 | 6 |
| Not promoted | – | 2 regressed, 9 no gain | 4 regressed, 2 no gain, 1 invalid, 2 errors |
| Final solver | 4.2 KiB | 11.4 KiB | 23.7 KiB |

\* Round 3 is missing from this total: the request spent its budget inside the model's reasoning and raised before returning, and GST records usage only for calls that produce a reply.

## Round by round

Each token count covers every model call in the round, including review. "Cost after" is the candidate's score, whether or not it was promoted.

### No thinking

| Round | Outcome | Cost before | Cost after | Tokens | Change |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | accepted | 1083.51 | 1068.11 | 3,792 | Local search after the greedy pass |
| 2 | regressed | 1068.11 | 1069.84 | 4,471 | Backup-aware greedy |
| 3 | no gain | 1068.11 | 1068.11 | 5,280 | Cheaper conflict scan |
| 4 | regressed | 1068.11 | 1078.54 | 11,193 | Bound the local-search loop |
| 5 | no gain | 1068.11 | 1068.11 | 11,974 | Skip swaps when coverage is complete |
| 6 | no gain | 1068.11 | 1068.11 | 12,615 | Repair pass for the last uncovered task |
| 7 | no gain | 1068.11 | 1068.11 | 12,262 | Retry of the repair pass |
| 8 | no gain | 1068.11 | 1068.11 | 12,006 | Bounded 2-opt swaps |
| 9 | no gain | 1068.11 | 1068.11 | 12,662 | Repair pass again |
| 10 | no gain | 1068.11 | 1068.11 | 11,947 | Gate swaps on uncovered tasks |
| 11 | accepted | 1068.11 | 895.99 | 11,869 | Expected cost over both willingness orders |
| 12 | no gain | 895.99 | 895.99 | 6,335 | Extend the same formula to backups |
| 13 | accepted | 895.99 | 895.99 | 6,758 | Replace one row with two smaller ones |
| 14 | no gain | 895.99 | 895.99 | 7,114 | Second variant of the 2-for-1 move |
| 15 | accepted | 895.99 | 883.91 | 7,431 | Chain cost per backup |

Round 13's gain is 0.0008 (895.9881 to 895.9873). It is the smallest accepted gain in either run.

### Thinking

| Round | Outcome | Cost before | Cost after | Tokens | Change |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | invalid | 1083.51 | rejected | 19,139 | Chain-cost rewrite, judged invalid |
| 2 | accepted | 1083.51 | 769.82 | 24,365 | Chain expected cost and global backup assignment |
| 3 | error | 769.82 | – | – | No JSON returned; budget spent in reasoning |
| 4 | accepted | 769.82 | 717.71 | 32,820 | Global greedy for backups |
| 5 | regressed | 717.71 | 711.28 | 28,216 | Removal and cross-row swap moves |
| 6 | accepted | 717.71 | 711.40 | 31,136 | Cross-row swaps without the small-case loss |
| 7 | accepted | 711.40 | 711.39 | 26,506 | Use the rest of the time budget |
| 8 | accepted | 711.39 | 710.59 | 20,471 | Longer ruin and recreate |
| 9 | accepted | 710.59 | 707.37 | 27,359 | More non-improving iterations |
| 10 | regressed | 707.37 | 707.87 | 38,174 | Precompute the noisy pool |
| 11 | regressed | 707.37 | 706.24 | 33,397 | Align chain caps and ruin by cost |
| 12 | regressed | 707.37 | 707.65 | 27,958 | Weight ruin by bucket cost |
| 13 | no gain | 707.37 | 707.37 | 45,951 | Longer chains for low-willingness rows |
| 14 | error | 707.37 | – | 55,833 | Reply without a hypothesis |
| 15 | no gain | 707.37 | 707.37 | 45,756 | Re-run backups after the rebuild |

Two rejected rounds are worth keeping in mind. Round 5 lowers the mean by 6.43, improving seven of the ten buckets, but raises `small_seed100` by 7.20, so the bucket gate rejects it. Round 11 reaches 706.24, below the incumbent's 707.37, but raises three buckets and is rejected when `low_willingness_seed501` rises by 6.73. Round 7's accepted gain is 0.0038.

The final solvers are the incumbents at the end of each run, copied verbatim from the journal: `results/solvers/no-thinking-15.py` (round 15) and `results/solvers/thinking-15.py` (round 9; the last six rounds were not promoted).

## What the run shows

1. **Thinking paid for itself on this task.** 707.37 against 883.91 for 3.3× the tokens. It also produced more unusable rounds: one invalid candidate and two protocol errors, against none without thinking. The extra budget is not free, and it is not wasted either.
2. **Review advice can be confidently wrong.** Without thinking, the adaptive reviewer proposed the same "runtime is the bottleneck" direction from round 4 through round 11. The score did not move until round 11, when the proposer ignored it and switched to the expected-cost formula. Review is a hint for the proposer, not a gate on the score.
3. **The bucket gate rejects real trade-offs and proxy noise alike.** Round 5 of the thinking run improves seven buckets and loses on one; round 11 raises three. Both are refused. Meanwhile rounds 13 (no thinking) and 7 (thinking) were promoted on gains of 0.0008 and 0.0038. On a fitted judge the harness cannot tell which is which.
4. **Neither solver found a shortcut.** Both final files import only `time`, keep `BUDGET_SEC` and the `_finalize` dedup step, and never read files, the environment, or the network. MTASA's preflight enforces the import list; the rest was checked by hand and by replaying the score.

## Caveats

- **The judge is a proxy, not the leaderboard.** MTASA's `official_like` scorer approximates the competition's scoring. Only one of its ten cases carries real online data; the rest of the scoring shape was fitted from probe submissions. The numbers here are local measurements and should not be compared with online leaderboard scores.
- **The development set is where the loop was tuned.** Every score here is measured on the ten cases the proposer saw. MTASA also ships `data/generated_cases/informs-seeds2.0` as a second bundle; scoring the final solvers against it is the transfer check, and it is left to the reader rather than run here.
- **The model is an alias.** `deepseek-flash` is a moving target. Reruns will not reproduce these exact round logs.
- **Timing.** The thinking solver spends almost the whole per-case budget; the no-thinking solver finishes early on most cases but not on every bundle. Both are budget-insensitive: re-scoring the final solvers at 10 s reproduces 707.37 and 883.91 exactly, because each solver stops on its own timer rather than the judge's.

## Reproducing a single score

`judge.py` is also usable by hand. It reads a bundle on stdin and prints one score JSON.

```sh
python3 -c 'import json; print(json.dumps({"artifact": {"solver.py": open("solver.py").read()}}))' \
  | python3 judge.py ../../../MTASA
```
