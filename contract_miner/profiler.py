"""A type-aware statistical profiler in the spirit of automatic constraint suggestion
tools (Deequ, Great Expectations profilers). It sees only data, never meaning.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .synth import TIMESTAMP_COLUMNS, PARTITION_COLUMN

MAX_ENUM = 30


def profile(table: str, frames: list[pd.DataFrame]) -> list[dict]:
    """Suggest constraints from a list of clean daily partitions."""
    allx = pd.concat(frames, ignore_index=True)
    skip = TIMESTAMP_COLUMNS[table] | {PARTITION_COLUMN[table]}
    out: list[dict] = []
    counts = np.array([len(f) for f in frames], float)
    out.append({"id": "prof.row_count_z", "kind": "row_count_z",
                "mu": float(counts.mean()), "sd": float(counts.std(ddof=1))})

    for col in allx.columns:
        s = allx[col]
        out.append({"id": f"prof.{col}.null_rate", "kind": "null_rate", "column": col})
        if col in skip:
            continue
        if pd.api.types.is_bool_dtype(s):
            continue
        if pd.api.types.is_numeric_dtype(s):
            x = s.dropna()
            out.append({"id": f"prof.{col}.range", "kind": "range", "column": col,
                        "min": float(x.min()), "max": float(x.max())})
            means = np.array([f[col].dropna().mean() for f in frames])
            out.append({"id": f"prof.{col}.mean_z", "kind": "mean_z", "column": col,
                        "mu": float(np.nanmean(means)), "sd": float(np.nanstd(means, ddof=1))})
        else:
            vals = s.dropna().unique()
            if len(vals) <= MAX_ENUM:
                out.append({"id": f"prof.{col}.in_set", "kind": "in_set", "column": col,
                            "values": sorted(map(str, vals))})
            elif all(f[col].is_unique for f in frames):
                out.append({"id": f"prof.{col}.unique", "kind": "unique", "columns": [col]})
    return out


# --------------------------------------------------------------------------
# Drift-aware baseline: seasonal differencing of batch statistics.
# --------------------------------------------------------------------------

def batch_stats(table: str, df: pd.DataFrame) -> dict[str, float]:
    """Per-partition summary statistics that the seasonal detector compares."""
    skip = TIMESTAMP_COLUMNS[table] | {PARTITION_COLUMN[table]}
    out = {"row_count": float(len(df))}
    for col in df.columns:
        out[f"{col}.null_rate"] = float(df[col].isna().mean()) if len(df) else 0.0
        if col in skip or pd.api.types.is_bool_dtype(df[col]):
            continue
        if pd.api.types.is_numeric_dtype(df[col]):
            x = df[col].dropna()
            out[f"{col}.mean"] = float(x.mean()) if len(x) else 0.0
            out[f"{col}.p95"] = float(x.quantile(0.95)) if len(x) else 0.0
    return out


def _gap(name: str, a: float, b: float) -> float:
    if name.endswith(".null_rate"):
        return abs(a - b)
    if a <= 0 or b <= 0:
        return 0.0 if a == b else float("inf")
    return abs(np.log(a / b))


class SeasonalProfiler:
    """Compare each partition with the same weekday one week earlier.

    Organic growth moves a statistic by a fraction of a percent per day, so the
    week over week log ratio stays small while a level shift (unit change,
    partial load, null burst) moves it a lot. Enumerations and keys do not
    drift, so they are kept as level constraints from the static profiler.
    The differenced series is far closer to exchangeable than the raw levels,
    which is what the split conformal bound in `calibrate` needs.
    """

    name = "profiler_seasonal"
    lag = 7

    def __init__(self, table: str, history, level_constraints: list[dict]):
        from .detector import Detector
        self.table = table
        self.history = history  # day -> clean Batch already accepted earlier
        self.level = Detector("profiler_level",
                              [c for c in level_constraints if c["kind"] in {"in_set", "unique"}])

    def _scores(self, b) -> dict[str, float]:
        ref = batch_stats(self.table, self.history(b.day - self.lag).df)
        cur = batch_stats(self.table, b.df)
        return {k: _gap(k, cur.get(k, 0.0), ref[k]) for k in ref}

    def calibrate(self, cal, fit=()):
        """Family-wise calibration with one combined statistic.

        Each statistic k gets a noise scale from the FIT window (95th percentile
        of its week over week gap). The partition score is T = max_k gap_k/scale_k,
        and the threshold is the maximum of T over the CAL window. Because T is a
        single statistic and the scales never touch CAL, the split conformal
        argument gives a false alarm bound of 1/(n+1) for the whole family,
        instead of K/(n+1) for K separately thresholded statistics.
        """
        self.level.calibrate(cal)
        fit = [b for b in fit if b.day - self.lag >= 0]
        if fit:
            per_fit = [self._scores(b) for b in fit]
            self.scale = {k: max(float(np.quantile([p[k] for p in per_fit], 0.95)), 1e-6)
                          for k in per_fit[0]}
        else:
            self.scale = None
        per = [self._scores(b) for b in cal]
        if self.scale is None:
            self.scale = {k: max(max(p[k] for p in per), 1e-6) for k in per[0]}
        self.threshold = max(self._combined(p)[0] for p in per)
        self.n_calib = len(cal)
        self.constraints = list(self.scale) + [c["id"] for c in self.level.constraints]
        return self

    def _combined(self, s):
        z = {k: v / self.scale[k] for k, v in s.items()}
        return max(z.values()), z

    def fired(self, b):
        t, z = self._combined(self._scores(b))
        out = []
        if t > self.threshold + 1e-12:
            out = [(f"seasonal.{k}", v, self.threshold) for k, v in
                   sorted(z.items(), key=lambda kv: -kv[1]) if v > self.threshold + 1e-12]
        return out + self.level.fired(b)

    def bound(self) -> float:
        return min(1.0, (1 + len(self.level.constraints)) / (self.n_calib + 1))

    def alarm(self, b) -> bool:
        return bool(self.fired(b))


class Union:
    def __init__(self, name, *parts):
        self.name, self.parts = name, parts

    def fired(self, b):
        return [f for p in self.parts for f in p.fired(b)]

    def alarm(self, b) -> bool:
        return any(p.alarm(b) for p in self.parts)
