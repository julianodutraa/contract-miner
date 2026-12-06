"""Full evaluation. Writes eval/results.json and prints markdown tables.

Usage: python eval/run_eval.py
"""
from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from contract_miner.experiment import (TEST, batches, build, detection_rates,  # noqa: E402
                                       false_alarm_rate)
from contract_miner.synth import CORRUPTIONS, corrupt  # noqa: E402

NAMES = ["profiler", "profiler_seasonal", "llm_v1", "llm_v2", "union"]
TABLES = ["job_runs", "db_capacity"]


def main() -> dict:
    t0 = time.time()
    res = {"protocol": {"fit_days": "0..119", "calibration_days": "120..179",
                        "test_days": "180..239",
                        "seasonal_profiler": "week over week log ratio of partition statistics, "
                                             "family wise threshold calibrated on days 120..179",
                        "seed": 7}, "tables": {}}
    for table in TABLES:
        dets = build(table, versions=("v1", "v2"))
        dets_flat = build(table, versions=("v1", "v2"), growth=False)
        r = {"constraints": {k: len(d.constraints) for k, d in dets.items() if k in NAMES and k != "union"},
             "rejected": {k: d.rejected for k, d in dets.items() if getattr(d, "rejected", None)},
             "falsified_on_calibration": {k: dets[k].falsified() for k in ("llm_v1", "llm_v2", "profiler")},
             "union_bound": {k: round(dets[k].bound(), 3) for k in ("profiler", "profiler_seasonal", "llm_v1", "llm_v2")},
             "false_alarm_growth": {n: round(false_alarm_rate(dets, n, table, True), 4) for n in NAMES},
             "false_alarm_no_growth": {n: round(false_alarm_rate(dets_flat, n, table, False), 4)
                                       for n in ("profiler", "profiler_seasonal", "llm_v1", "llm_v2", "union")}}
        r["detection"] = {c: {k: round(v, 4) for k, v in d.items()}
                          for c, d in detection_rates(dets, NAMES, table).items()}
        # which constraints raise the false alarms of the static profiler under growth
        fa_cause = Counter()
        for b in batches(table, tuple(TEST)):
            for cid, _, _ in dets["profiler"].fired(b):
                fa_cause[cid] += 1
        r["profiler_false_alarm_causes"] = dict(fa_cause.most_common(6))
        # which LLM v2 constraints catch each corruption
        catch = {}
        for cname in CORRUPTIONS[table]:
            cnt = Counter()
            for b in batches(table, tuple(TEST)):
                for cid, _, _ in dets["llm_v2"].fired(corrupt(b, cname)):
                    cnt[cid] += 1
            catch[cname] = dict(cnt.most_common(2))
        r["llm_v2_catches"] = catch
        res["tables"][table] = r

    # Sensitivity: where does the union stop seeing a statistical corruption?
    dets = build("job_runs", versions=("v1", "v2"))
    test = batches("job_runs", tuple(TEST))

    def shift(df, rng, k):
        df["queue_wait_s"] = df["queue_wait_s"] * k
        return df

    def drop(df, rng, f):
        return df.loc[rng.uniform(size=len(df)) >= f].reset_index(drop=True)

    def nulls(df, rng, f):
        i = np.flatnonzero(df["status"].to_numpy() == "success")
        i = rng.choice(i, size=max(1, int(f * len(i))), replace=False)
        df.loc[df.index[i], "rows_out"] = np.nan
        return df

    sweeps = {"queue_wait_multiplier": (shift, [1.05, 1.1, 1.2, 1.3, 1.5, 2.0]),
              "partial_load_fraction_dropped": (drop, [0.02, 0.05, 0.1, 0.15, 0.2, 0.3]),
              "null_burst_fraction": (nulls, [0.002, 0.005, 0.01, 0.02, 0.05, 0.1])}
    sens = {}
    for key, (fn, levels) in sweeps.items():
        sens[key] = {}
        for lv in levels:
            hits = 0
            for b in test:
                rng = np.random.default_rng([7, b.day, int(lv * 1000)])
                x = type(b)(b.table, b.day, b.partition, fn(b.df.copy(), rng, lv))
                hits += dets["union"].alarm(x)
            sens[key][str(lv)] = round(hits / len(test), 4)
    res["sensitivity_union_job_runs"] = sens
    print("\nsensitivity (union, job_runs):", json.dumps(sens, indent=1))

    for table, r in res["tables"].items():
        print(f"\n## {table}\n")
        print("| corruption | " + " | ".join(NAMES) + " |")
        print("|---|" + "---|" * len(NAMES))
        for c, d in r["detection"].items():
            print(f"| {c} | " + " | ".join(f"{100 * d[n]:.0f}%" for n in NAMES) + " |")
        print("| **false alarm, growth** | " + " | ".join(
            f"{100 * r['false_alarm_growth'][n]:.1f}%" for n in NAMES) + " |")
        print("\nfalse alarm without growth:", r["false_alarm_no_growth"])
        print("falsified:", r["falsified_on_calibration"])
        print("profiler FA causes:", r["profiler_false_alarm_causes"])
    res["runtime_s"] = round(time.time() - t0, 1)
    out = ROOT / "eval" / "results.json"
    out.write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    print(f"\nwrote {out} in {res['runtime_s']}s")
    return res


if __name__ == "__main__":
    main()
