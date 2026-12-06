# Meituan AutoSolver: a scored task

GST was extracted from [MTASA](https://github.com/Nerolithos/MTASA), a Meituan hackathon system in which a coding agent improves a delivery solver against a deterministic judge. This example runs that loop directly: MTASA's own judge, its ten development cases, a 15-round budget, and a single model as the proposer. It is the repository's first task with a real evaluator, a real baseline, and model-written code.

The task is small on purpose. One file, one number, no tools. The starting point is MTASA's own density-aware greedy baseline: it ranks candidate rows by the expected per-task chain cost and keeps the first conflict-free pass. It scores 1083.51 on the ten cases. The competition's example solver, a plain `total_score` sort that ignores willingness, scores 1720.97 under the same judge.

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

The runs in this directory were made against MTASA `7534095`. MTASA's judge rewrites the solver's `BUDGET_SEC = 10.0` line to a local budget, 25 s by default. The online limit is 10 s on Meituan's servers, which ran about 3× faster than this machine in our measurements; 25 s local is therefore roughly the online budget. The results below use the 25 s default, so they are measured on the machine's slower clock. A fourth argument to `judge.py` changes the budget; the [timing caveat](#caveats) records how the thinking solver's score moves with it.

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

## Out-of-sample

The round tables above are in-sample: every score was measured on the ten cases the proposer saw. Two more bundles were used to check whether the gains survive on cases the loop never touched: `calibrated 2`, a second fitted bundle shipped with MTASA, and `informs-seeds2.0`, assembled by the team from real dispatch snapshots.

### Where `informs-seeds2.0` comes from

It is assembled, not collected. Each case is built from one `dt + dispatch_time` dispatch snapshot in the [Meituan INFORMS TSL Research Challenge](https://github.com/meituan/Meituan-INFORMS-TSL-Research-Challenge) 2025 open dataset: nearby orders are sampled down to 6, 15, 30 or 40 tasks, nearby couriers are sampled into normal, low-willingness, scarce and high-noise variants, and the rows are written in the 2026 task's `task_id_list / courier_id / total_score / willingness` format. `total_score` comes from approximate route distance plus current load, wait time, promise slack, a combo discount and noise; `willingness` comes from a smoothed historical acceptance rate scaled by distance, load, bundle size and slack. Two things were then aligned to the 2026 online task rather than left to the snapshot: the average willingness pressure (about 0.30, the level decoded from the team's probe submissions) and, for `large_seed301`, the official skeleton — 40 tasks, 80 couriers, all 780 task pairs, 27–53 couriers per pair, 33,780 rows.

### Results

All numbers are at the solver's own 10-second budget, so they line up with the competition's per-case limit.

| Bundle | Baseline | 15 rounds, no thinking | 15 rounds, thinking |
| --- | ---: | ---: | ---: |
| Development, in sample | 1083.51 | 883.91 (−18.4%) | **710.20** (−34.5%) |
| `calibrated 2` | 1072.08 | 889.29 (−17.1%) | **729.55** (−32.0%) |
| `informs-seeds2.0` | 1589.03 | 1573.17 (−1.0%) | **1028.09** (−35.3%) |

The dev row reads 710.20 here and 707.37 in the tables above because of the budget: the judge rewrites `BUDGET_SEC` to 25 s by default, and the thinking solver spends whatever it is given. At 10 s it loses 2.8 points. The no-thinking solver converges on its own timer and scores 883.91 either way.

### What was matched

The assembled cases reproduce the shape of their development counterparts. Counts, combo share and mean willingness:

| Case | Tasks / couriers | Combo share | Mean willingness |
| --- | --- | ---: | ---: |
| `tiny_seed42` | 6 / 12 → 6 / 10 | 0.72 → 0.64 | 0.34 → 0.32 |
| `small_seed100` | 15 / 27 → 15 / 28 | 0.88 → 0.77 | 0.39 → 0.34 |
| `medium_seed201` | 30 / 62 → 30 / 60 | 0.93 → 0.87 | 0.29 → 0.32 |
| `medium_seed202` | 30 / 62 → 30 / 60 | 0.93 → 0.88 | 0.43 → 0.31 |
| `medium_seed203` | 30 / 62 → 30 / 60 | 0.93 → 0.88 | 0.40 → 0.30 |
| `large_seed301` | 40 / 80 → 40 / 80 | 0.90 → 0.91 | 0.30 → 0.30 |
| `large_seed302` | 40 / 80 → 40 / 80 | 0.90 → 0.91 | 0.25 → 0.30 |
| `low_willingness_seed501` | 30 / 62 → 30 / 60 | 0.93 → 0.92 | 0.05 → 0.19 |
| `scarce_couriers_seed401` | 40 / 22 → 40 / 20 | 0.95 → 0.90 | 0.21 → 0.31 |
| `high_noise_seed601` | 30 / 62 → 30 / 60 | 0.93 → 0.88 | 0.32 → 0.31 |

Candidate density and the cost scale were not matched, because both are set by the snapshots. Eight of the ten cases carry 45–75% fewer candidate rows than their development counterpart (seven in the 45–63% range, `low_willingness` at 75%); the two large cases are within 2%, having been built on the official skeleton. Cost means are 3–60% lower than their counterparts except `small_seed100`, which is 17% higher, and cost CV is higher on nine of the ten. The thinner pools are why the greedy baseline sits at 1589 instead of 1083: more tasks end up uncovered at 100 points each. This is a structural imitation, not a distributional twin, and the two out-of-sample scores should be read as a directional check.

### Reading

- **The thinking solver transfers.** −34.5% in sample, −32.0% on the second fitted bundle, −35.3% on the real-snapshot bundle. What it learned — chain expected cost, global assignment for backups, spending the budget — is a property of the problem, not of these ten files.
- **The no-thinking solver does not.** −18.4% and −17.1% while the case structure is familiar, then −1.0% on the real snapshots. Its four promotions were fitted to the development set: the swap moves and the budget heuristics stopped paying as soon as the pools got thinner.
- **One extra bundle changed the reading of one run.** The in-sample table makes both runs look like they work, at different prices. The third column is what separates them, and it costs nine scores.

## Caveats

- **The judge is a proxy, not the leaderboard.** MTASA's `official_like` scorer approximates the competition's scoring. Only one of its ten cases carries real online data; the rest of the scoring shape was fitted from probe submissions. The numbers here are local measurements and should not be compared with online leaderboard scores.
- **The development set is where the loop was tuned.** Every in-sample score comes from the ten cases the proposer saw. [Out-of-sample](#out-of-sample) is the check against two bundles it never saw, and it is the reason the no-thinking run should be read as a fitted result.
- **The model is an alias.** `deepseek-flash` is a moving target. Reruns will not reproduce these exact round logs.
- **Timing.** The no-thinking solver converges early and scores 883.91 at either budget. The thinking solver spends the whole per-case allowance, so its score depends on the budget: 707.37 at the judge's 25 s local default, 710.20 at the competition's 10 s. Every number in the out-of-sample table is at 10 s.

## Reproducing a single score

`judge.py` is also usable by hand. It reads a bundle on stdin and prints one score JSON.

```sh
python3 -c 'import json; print(json.dumps({"artifact": {"solver.py": open("solver.py").read()}}))' \
  | python3 judge.py ../../../MTASA
```
