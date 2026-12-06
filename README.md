# contract-miner

LLM-proposed data contracts, falsified against clean history, repaired from evidence, and combined with a drift-aware statistical profiler under a split conformal false alarm guarantee.

## Executive summary

Every data platform eventually ships a bad partition that passes all of its checks: durations silently switch from seconds to milliseconds, a replay duplicates yesterday's rows, a join starts reporting more bytes used than allocated. The checks that exist are usually of two kinds, and both fail in predictable ways. Hand written contracts encode meaning but cover only what someone had time to write. Automatically profiled checks (min, max, mean, null rate learned from history) cover everything but encode no meaning, and on a growing platform they decay into noise: in this benchmark a textbook profiler raises an alarm on 80% of perfectly clean days for one table and on 100% for the other. A check that fires every day is a check nobody reads.

This project asks whether a language model can write the meaning half of the contract, and what it takes to trust it. The answer it measures is: yes, with two non negotiable guardrails. First, every constraint the model proposes is executed against clean history before it is deployed; in the first draft that falsified 2 of 32 constraints and exposed 1 that could never fire, and a single feedback round with concrete violating rows repaired all three. Second, the model's contract is paired with a statistical detector that compares each partition with the same weekday a week earlier and is calibrated as one family, which keeps a provable false alarm bound under organic growth.

The combined detector caught 100% of 17 injected fault types across two tables (60 trials each) at 0% false alarms on 60 clean days of a growing platform. Neither half does that alone: the model's contract missed 7 of 17 fault types (every one of them a statistical fault such as a partial load), and the statistical detector missed the semantic ones (a start and finish timestamp swap, a replayed partition date) entirely. The business translation: fewer silent data incidents reaching dashboards and models, and an alert stream quiet enough that people act on it.

The limits are reported alongside the wins: the statistical side does not see a partial load until about 20% of rows are gone, nor a null burst until about 10% of values are missing, and the model never proposed the one hard invariant (`rows_out` is present on every successful run) that would have caught null bursts at any size.

## What it does

```
 clean history ──► profiler (ranges, means)                 naive baseline
               ──► seasonal profiler (week over week)  ─┐
 schema + 15 sample rows ──► LLM contract v1            │
          │                       │                     ├─► combined detector ► alarm + evidence
          │      run on clean history: falsified?       │
          │      vacuous? one violating row each         │
          └──────────── repair prompt ──► LLM contract v2 ┘
```

All detectors are calibrated on the same window of clean partitions and scored on the same test partitions, clean and corrupted.

## Results

Protocol: one partition per day. Days 0 to 119 fit the profiler, days 120 to 179 calibrate every detector, days 180 to 239 are the test window. Each of the 17 corruptions is injected into each of the 60 test partitions. The platform grows (job volume about 0.4% per day, tablespace usage 0.05% to 0.3% per day). Numbers are produced by `python eval/run_eval.py` and stored in `eval/results.json`.

### job_runs (orchestrator task attempts)

| corruption | static profiler | seasonal profiler | LLM v1 | LLM v2 | combined (seasonal + v2) |
|---|---|---|---|---|---|
| unit_ms (duration in ms) | 100% | 100% | 100% | 100% | 100% |
| start_finish_swap (3% rows) | 80% | 0% | 100% | 100% | 100% |
| null_burst (10% of rows_out) | 100% | 100% | 2% | 0% | 100% |
| status_case (SUCCESS) | 100% | 100% | 100% | 100% | 100% |
| duplicate_rows (2%) | 100% | 100% | 100% | 100% | 100% |
| partial_load (60% dropped) | 82% | 100% | 2% | 0% | 100% |
| stale_partition (date of yesterday) | 80% | 0% | 100% | 100% | 100% |
| retry_overflow (try > max) | 100% | 90% | 100% | 100% | 100% |
| queue_wait_shift (3x) | 100% | 100% | 2% | 0% | 100% |
| zeroed_output (15% rows_out = 0) | 100% | 15% | 2% | 100% | 100% |
| **false alarms on clean days, growth** | **80.0%** | **0.0%** | **1.7%** | **0.0%** | **0.0%** |
| false alarms on clean days, no growth | 23.3% | 5.0% | 0.0% | 0.0% | 5.0% |

### db_capacity (hourly tablespace snapshots)

| corruption | static profiler | seasonal profiler | LLM v1 | LLM v2 | combined |
|---|---|---|---|---|---|
| used_gt_alloc (5% rows) | 100% | 100% | 100% | 100% | 100% |
| free_pct_fraction (0..1 not 0..100) | 100% | 100% | 0% | 0% | 100% |
| used_unit_kib | 100% | 100% | 0% | 0% | 100% |
| duplicate_rows | 100% | 100% | 100% | 100% | 100% |
| partial_load (3 of 12 databases missing) | 100% | 100% | 0% | 0% | 100% |
| stale_partition | 100% | 0% | 100% | 100% | 100% |
| db_renamed (one database id upper cased) | 100% | 100% | 0% | 0% | 100% |
| **false alarms on clean days, growth** | **100%** | **0.0%** | **0.0%** | **0.0%** | **0.0%** |

The static profiler's detection column is not an achievement: a detector that alarms on 80% to 100% of clean days "detects" almost anything. Its false alarms come from mean and range checks on columns that grow (`rows_in.mean_z` fired on 37 of 60 clean days, `used_bytes.range` on all 60).

### What the model got wrong, and what fixed it

The model (Claude Sonnet as an isolated subagent, see `llm/PROVENANCE.md`) saw only column descriptions and 15 or 12 sample rows per table. Its first contract had three defects, all found by running it on clean history, none by reading it:

1. `try_number >= 1` is false for skipped and upstream failed attempts, which have `try_number = 0`. The random sample it was shown happened to contain only successful runs.
2. `free_pct == allocated_bytes-used_bytes` confuses a percentage with a byte difference; it fails on 100% of rows.
3. `rows_out == rows_in for passthrough tasks` was written with an empty `in` list, so it matched no row and could never fire.

The repair prompt (`llm/repair_prompt_v2.md`) contains only clean data evidence: the violation rate and one violating row per falsified constraint, and the list of vacuous ones. The second contract scoped `try_number >= 1` to successful runs, enumerated the passthrough task ids, and dropped the free percentage formula instead of fixing it, because the closed constraint language cannot express `100 * (a-b) / a`. The repaired passthrough rule, which the model was never told about any corruption, is what lifts `zeroed_output` from 2% to 100%.

### Sensitivity of the combined detector (job_runs, 60 trials per level)

| queue wait multiplier | 1.05 | 1.1 | 1.2 | 1.3 |
|---|---|---|---|---|
| detected | 3% | 25% | 98% | 100% |

| fraction of rows dropped | 5% | 10% | 15% | 20% | 30% |
|---|---|---|---|---|---|
| detected | 0% | 10% | 35% | 88% | 100% |

| fraction of rows_out nulled | 1% | 2% | 5% | 10% |
|---|---|---|---|---|
| detected | 0% | 0% | 33% | 100% |

Statistical checks have a noise floor; semantic invariants do not. A `not_null(rows_out) where status == success` constraint would catch a single null. Neither model draft proposed it.

## Method

**Constraint language.** `contract_miner/dsl.py` defines a closed set of kinds (`not_null`, `range`, `in_set`, `compare`, `equals_expr`, `partition_match`, `unique`, `row_count`, plus batch statistics used by the profiler), each with an optional conjunctive `where` filter. Model output is validated field by field; unknown kinds or columns are rejected. No model generated code is executed. Every constraint maps a partition to a score: the fraction of applicable rows that violate it, or a batch statistic.

**Split conformal thresholds.** For constraint `c` and clean calibration partitions `B_1..B_n`, the threshold is `tau_c = max_i s_c(B_i)`. If a new clean partition is exchangeable with the calibration set, its score's rank among the `n + 1` is uniform, so

```
P( s_c(B_new) > tau_c ) <= 1 / (n + 1)
```

and by Boole's inequality a detector with `K` separately thresholded constraints has a false alarm rate of at most `K / (n + 1)`. With `n = 60` and the static profiler's 29 constraints on job_runs that bound is 47.5%, and in the no growth world the measured rate (23.3%) shows the bound is not just theory: multiplicity alone makes the naive profiler noisy before drift is even considered. Semantic invariants escape this cost: a constraint that is exactly true on clean data has `tau_c = 0` and contributes nothing to the false alarm rate, whatever `K` is.

**Seasonal profiler with family wise calibration.** For each column statistic `k` (null rate, mean, 95th percentile, row count) the gap to the same weekday one week earlier is `g_k = |log(s_k(d) / s_k(d-7))|` (absolute difference for null rates). A scale `sigma_k` is taken from the fit window only (95th percentile of `g_k`), the partition score is the single statistic `T = max_k g_k / sigma_k`, and its threshold is the maximum of `T` over the calibration window. Because `T` is one statistic and `sigma` never touches calibration data, the conformal argument bounds the false alarm rate of the whole family by `1 / (n + 1)`, plus `1 / (n + 1)` for each level check kept from the profiler (enumerations and keys), which gives 6.6% for job_runs and 4.9% for db_capacity. Differencing removes slow growth, so the differenced series is much closer to exchangeable than the raw levels.

**Falsification and repair.** `contract_miner/feedback.py` runs a contract on the calibration window, lists constraints with non zero clean violation (wrong beliefs) and constraints whose filter never matches a row (vacuous), attaches one concrete violating row, and builds the repair prompt. Wrong beliefs are not silently kept: they would survive only as soft checks with a learned tolerance, which is exactly what made `try_number >= 1` cause the 1.7% false alarm of v1 (one clean day where the share of skipped and blocked runs exceeded its calibration maximum, as the `1 / (n + 1)` bound predicts).

## Honest limitations

The data is synthetic and the corruptions were designed by the author, so the 100% combined detection says the two halves are complementary on these fault types, not that the system catches every real incident. Several corruptions are large (60% of rows dropped, a 3x shift); the sensitivity tables show where detection actually starts. The model saw a single random sample per table; a different sample or model would write a different contract, and only one model session (two turns) was measured. The no growth false alarm of the seasonal profiler on job_runs (5.0%, 3 of 60 days) is inside its 6.6% bound but is not zero. The seasonal profiler assumes the partition from seven days earlier was itself clean. Calibration uses 60 partitions; tighter guarantees need longer clean history or fewer level checks.

## Run it

Python 3.10 or newer, with the three packages in `requirements.txt` (numpy, pandas, pytest) installed in your environment.

```
python -m pytest -q          # 19 tests, a few seconds
python examples/demo.py      # one clean and three corrupted partitions
python eval/run_eval.py      # full benchmark, about 2 minutes, rewrites eval/results.json
```

The evaluation replays the stored model outputs in `llm/`, so it needs no API key and is deterministic. `python llm/rebuild.py` regenerates the prompts and the falsification evidence from code.

## Layout

```
contract_miner/synth.py       synthetic tables and the corruption suite
contract_miner/dsl.py         constraint language, validation and scoring
contract_miner/profiler.py    static profiler and the seasonal, family wise calibrated profiler
contract_miner/detector.py    split conformal thresholds for a constraint family
contract_miner/feedback.py    falsification evidence and the repair prompt
contract_miner/experiment.py  shared protocol (fit, calibration and test windows)
llm/                          prompts, raw model outputs, provenance, rebuild.py
eval/run_eval.py              benchmark that produces eval/results.json
ARTICLE.md                    long form write up of the project
```

## License

MIT
