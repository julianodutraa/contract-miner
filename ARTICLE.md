# The check that fires every day

Many data quality incidents are not missed for lack of a check. They are caught late because the right check existed and nobody looked at it anymore. It had fired on Monday, on Tuesday and on Wednesday, each time for a harmless reason, and by Thursday the alert channel had become wallpaper. When the real incident arrived, the signal was already there, buried under its own history.

That is the problem this project starts from, and it shapes the question. It is easy to ask whether a language model can write data quality checks. It obviously can; it will write dozens in a few seconds. The useful question is whether the checks it writes can be trusted on a platform that grows every day, and what has to be built around the model before the answer is yes.

## Two kinds of checks, two kinds of failure

Data contracts in practice come from two places. Engineers write rules that encode meaning: a task cannot finish before it started, a tablespace cannot use more bytes than it has allocated, a retry counter cannot exceed its budget. These rules are precise and almost never wrong, but they only cover what somebody had time to write down. Profilers, the automatic suggestion engines inside most data quality tools, cover everything: they learn minimum, maximum, mean and null rate for every column from history and alarm when a partition leaves that envelope. They need no human time, and they know nothing.

To measure both honestly I generated two synthetic tables that look like the telemetry a data platform team lives with. One holds orchestrator task attempts, with statuses, retries, durations, queue waits and row counts. The other holds hourly tablespace capacity snapshots for a fleet of databases. Both grow the way real platforms do: job volume by about 0.4% a day, storage by a fraction of a percent a day. I then wrote 17 corruptions modelled on incidents that actually happen: a unit change from seconds to milliseconds, swapped timestamps, a replayed partition carrying yesterday's date, a partial load, a database renamed upstream, a percentage that quietly became a fraction.

The textbook profiler, fitted on 120 days of clean data and calibrated on the next 60, raised an alarm on 80% of clean test days for the jobs table and on 100% of them for the capacity table. Every mean drifts, every maximum is eventually exceeded. The profiler "detects" every corruption, and it would also detect a perfectly good Tuesday. This is the wallpaper problem, measured.

## Letting the model write the meaning

The model's job was the half that profilers cannot do. A Claude Sonnet instance, isolated from the repository, received the column descriptions, about a dozen sample rows per table and a closed constraint language: not null, range, set membership, row level comparison, arithmetic equality, partition date match, uniqueness, all with optional filters. The language is closed on purpose. Nothing the model writes is executed as code; it is parsed, validated against the schema and evaluated by a small interpreter.

The first draft was good. It found the timestamp ordering, the duration formula, the retry budget, the uniqueness of keys, the used versus allocated relation and the partition date match, all from descriptions and samples. It was also wrong in three places, and none of them would have been caught by reading it.

It required `try_number >= 1`. Attempts that were skipped or blocked by an upstream failure have a try number of zero, and the random sample the model saw happened to contain only successful runs. It wrote the free space percentage as a byte difference, a rule that fails on every row. And it wrote a sensible rule, that passthrough tasks write as many rows as they read, with an empty filter list, so it selected nothing and could never fire.

## Falsify before you deploy

The fix is the oldest idea in science applied to configuration: run the hypothesis against data you know is good before you trust it. Every proposed constraint is evaluated on 60 clean partitions. A rule that clean data violates is a wrong belief. A rule whose filter never matches is dead code. For each, the evaluator extracts the violation rate and one concrete violating row, and that evidence, and nothing else, goes back to the model.

One round was enough. The second draft scoped the retry rule to successful runs, enumerated the passthrough task identifiers, and dropped the percentage formula rather than fixing it, because the constraint language cannot express `100 * (allocated-used) / allocated`. I find that last decision more reassuring than a clever workaround would have been. And the revived passthrough rule, which the model wrote without knowing any corruption existed, became the only check that caught outputs silently zeroed on 15% of successful runs.

## A guarantee you can state, and where it breaks

Thresholds are where most data quality systems become folklore. Here every detector uses the same rule: the threshold for a check is the highest score it reached on the clean calibration window. That rule has a precise meaning. If a new clean partition is exchangeable with the calibration partitions, the chance that it beats all of them is at most `1 / (n + 1)`. With 60 calibration days, that is 1.6% per check.

Per check is the catch. A profiler with 29 independently thresholded checks has a family bound of 29 out of 61, almost one in two days, and in a world with no growth at all the naive profiler still alarmed on 23% of clean days. Multiplicity alone makes it noisy before drift arrives. Semantic invariants escape this arithmetic entirely: a rule that is exactly true on clean data has a threshold of zero and contributes nothing to the false alarm rate, however many of them you add.

For the statistical half I replaced the levels with week over week log ratios of partition statistics, which strips out slow growth, and calibrated them as one family: each statistic is scaled by its noise in the fit window, and only the maximum scaled gap is thresholded. That single statistic restores a family bound of `1 / (n + 1)` plus one term per kept enumeration or key check, 6.6% for the jobs table. On the growing platform it raised zero alarms in 60 clean days on either table.

## What the combination bought

Together, the repaired contract and the seasonal profiler caught all 17 corruption types in every one of 60 trials, at zero false alarms on clean days. Separately they did not come close. The model's contract missed 7 of the 17 types, every one of them statistical: partial loads, shifted queue waits, a renamed database, unit changes in columns it had no formula for. The seasonal profiler missed the swapped timestamps and the replayed partition date completely, because those faults leave every statistic unchanged.

The perfect score deserves suspicion, so the repository also measures where it stops. A partial load is rarely seen below 15% of rows lost and is reliably caught only at 20%. A null burst needs about 10% of values missing. A queue wait shift is caught reliably at 20% and barely at 10%. The cheapest improvement would not come from better statistics at all: a single rule saying that successful runs always report their output count would catch one missing value. Neither draft of the contract contained it, and no amount of calibration can invent a rule nobody proposed.

## What I would take to production

Three things, in order. Treat model written constraints as hypotheses and run them on clean history before they can page anyone; in this experiment that step found every defect in the draft. Keep semantic invariants and statistical checks as separate families, because they fail in opposite ways and their false alarm costs add up differently. And state the guarantee, including its assumption: the bound holds while history is exchangeable, which is exactly why the statistics must be differenced on a platform that grows.

The data here is synthetic, the corruptions were written by me, and one model session was measured, so the numbers describe a mechanism rather than a promise. The mechanism is the point: a language model is a fast and surprisingly good author of meaning, and a poor judge of its own correctness. The verification has to come from the data.

Code, prompts, raw model outputs and the full benchmark: https://github.com/julianodutraa/contract-miner
