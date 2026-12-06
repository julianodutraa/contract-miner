"""Synthetic daily partitions for two pipeline-facing tables, plus a corruption suite.

Each table is produced one daily partition at a time, deterministically from
(seed, table, day). A `growth` switch controls slow organic drift (volume and
magnitude growth), which is what real platforms look like and what breaks the
exchangeability assumption behind history-based thresholds.

Tables
------
job_runs     : one row per orchestrator task attempt (DAG task runs).
db_capacity  : hourly tablespace capacity snapshots for a fleet of databases.
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass

import numpy as np
import pandas as pd

BASE_DATE = _dt.date(2026, 1, 1)
DAY_S = 86_400

DAGS = [
    "ingest_events", "compact_parquet", "build_features", "export_reports",
    "refresh_dims", "backfill_metrics", "vacuum_stats", "sync_catalog",
]
DAG_MAX_TRIES = {d: t for d, t in zip(DAGS, [3, 1, 5, 3, 1, 3, 5, 3])}
DAG_MEDIAN_S = {d: m for d, m in zip(DAGS, [240, 900, 600, 120, 60, 1500, 300, 90])}
TASK_KINDS = ["filter", "join", "passthrough", "aggregate"]
STATUSES = ["success", "failed", "skipped", "upstream_failed"]
STATUS_P = [0.90, 0.05, 0.03, 0.02]

DBS = [f"db{i:02d}" for i in range(1, 13)]
TABLESPACES = ["DATA", "INDEX", "TEMP"]
GIB = 1024 ** 3

JOB_RUNS_SCHEMA = {
    "run_id": "string, primary key of a task attempt",
    "run_date": "string YYYY-MM-DD, the daily partition the row belongs to",
    "dag_id": "string, orchestrator DAG name",
    "task_id": "string, '<dag_id>.<kind>_<n>' where kind is filter, join, passthrough or aggregate",
    "status": "string, final state of the attempt",
    "try_number": "int, attempt number of the final try",
    "max_tries": "int, retry budget configured on the DAG",
    "started_at": "float epoch seconds UTC, when the task started executing",
    "finished_at": "float epoch seconds UTC, when the task stopped executing",
    "duration_s": "float seconds the task executed",
    "queue_wait_s": "float seconds the task waited in the executor queue before starting",
    "rows_in": "float, rows read by the task",
    "rows_out": "float, rows written by the task",
}

DB_CAPACITY_SCHEMA = {
    "snapshot_date": "string YYYY-MM-DD, the daily partition the row belongs to",
    "snapshot_ts": "int epoch seconds UTC, hourly snapshot time",
    "db_name": "string, database identifier",
    "tablespace": "string, tablespace name",
    "autoextend": "bool, whether the tablespace grows automatically",
    "allocated_bytes": "int, bytes currently allocated to the tablespace",
    "used_bytes": "int, bytes currently used inside the allocation",
    "max_bytes": "int, hard ceiling the allocation may grow to",
    "free_pct": "float, percentage of the allocation that is free",
}

TIMESTAMP_COLUMNS = {
    "job_runs": {"started_at", "finished_at"},
    "db_capacity": {"snapshot_ts"},
}
PARTITION_COLUMN = {"job_runs": "run_date", "db_capacity": "snapshot_date"}


def day_str(day: int) -> str:
    return (BASE_DATE + _dt.timedelta(days=day)).isoformat()


def _rng(seed: int, table: str, day: int, salt: int = 0) -> np.random.Generator:
    return np.random.default_rng([seed, sum(map(ord, table)), day, salt])


def job_runs(day: int, seed: int = 7, growth: bool = True) -> pd.DataFrame:
    rng = _rng(seed, "job_runs", day)
    g = day if growth else 0
    weekday = (BASE_DATE + _dt.timedelta(days=day)).weekday()
    lam = 800 * (1 + 0.004 * g) * (0.75 if weekday >= 5 else 1.0)
    n = int(rng.poisson(lam))
    day0 = int(_dt.datetime(BASE_DATE.year, BASE_DATE.month, BASE_DATE.day,
                            tzinfo=_dt.timezone.utc).timestamp()) + day * DAY_S

    dag = rng.choice(DAGS, size=n, p=[0.22, 0.08, 0.16, 0.14, 0.12, 0.06, 0.08, 0.14])
    kind = rng.choice(TASK_KINDS, size=n, p=[0.40, 0.20, 0.25, 0.15])
    k = rng.integers(0, 4, size=n)
    task = np.array([f"{d}.{kk}_{i}" for d, kk, i in zip(dag, kind, k)])
    status = rng.choice(STATUSES, size=n, p=STATUS_P)
    max_tries = np.array([DAG_MAX_TRIES[d] for d in dag])

    try_number = np.zeros(n, dtype=int)
    ran = (status == "success") | (status == "failed")
    geo = np.minimum(rng.geometric(0.8, size=n), max_tries)
    try_number[status == "success"] = geo[status == "success"]
    try_number[status == "failed"] = max_tries[status == "failed"]

    median = np.array([DAG_MEDIAN_S[d] for d in dag]) * (1 + 0.002 * g)
    duration = np.round(median * rng.lognormal(0.0, 0.5, size=n))
    duration = np.maximum(duration, 1.0)
    started = day0 + rng.integers(0, DAY_S - 4 * 3600, size=n).astype(float)
    finished = started + duration
    queue_wait = np.round(rng.lognormal(np.log(25.0), 0.7, size=n), 1)

    rows_in = np.round(50_000 * (1 + 0.004 * g) * rng.lognormal(0.0, 0.9, size=n))
    factor = np.where(kind == "filter", rng.uniform(0.3, 1.0, size=n),
             np.where(kind == "join", rng.uniform(0.8, 1.8, size=n),
             np.where(kind == "passthrough", 1.0, rng.uniform(0.001, 0.05, size=n))))
    rows_out = np.round(rows_in * factor)

    df = pd.DataFrame({
        "run_id": [f"{day_str(day)}-{i:06d}" for i in range(n)],
        "run_date": day_str(day),
        "dag_id": dag,
        "task_id": task,
        "status": status,
        "try_number": try_number,
        "max_tries": max_tries,
        "started_at": np.where(ran, started, np.nan),
        "finished_at": np.where(ran, finished, np.nan),
        "duration_s": np.where(ran, duration, np.nan),
        "queue_wait_s": np.where(ran, queue_wait, np.nan),
        "rows_in": np.where(ran, rows_in, np.nan),
        "rows_out": np.where(status == "success", rows_out, np.nan),
    })
    return df


def db_capacity(day: int, seed: int = 7, growth: bool = True) -> pd.DataFrame:
    g = day if growth else 0
    rng_static = _rng(seed, "db_capacity_static", 0)
    n_ts = len(DBS) * len(TABLESPACES)
    base_used = rng_static.uniform(20, 400, size=n_ts) * GIB
    daily_growth = rng_static.uniform(0.0005, 0.003, size=n_ts)
    autoext = rng_static.uniform(size=n_ts) < 0.7
    fixed_alloc = base_used * rng_static.uniform(1.6, 2.4, size=n_ts)
    chunk = np.round(base_used * 0.10 / GIB) * GIB + GIB

    rng = _rng(seed, "db_capacity", day)
    day0 = int(_dt.datetime(BASE_DATE.year, BASE_DATE.month, BASE_DATE.day,
                            tzinfo=_dt.timezone.utc).timestamp()) + day * DAY_S
    rows = []
    hours = np.arange(24)
    for j in range(n_ts):
        db, ts = DBS[j // 3], TABLESPACES[j % 3]
        trend = base_used[j] * (1 + daily_growth[j] * g)
        wave = 1 + 0.02 * np.sin(2 * np.pi * (hours + j) / 24)
        noise = rng.normal(1.0, 0.004, size=24)
        used = np.round(trend * wave * noise)
        if autoext[j]:
            alloc = np.ceil(used / (0.85 * chunk[j])) * chunk[j]
            maxb = np.full(24, np.round(fixed_alloc[j] * 3))
        else:
            alloc = np.full(24, np.round(fixed_alloc[j]))
            maxb = alloc.copy()
        free = np.round(100 * (alloc - used) / alloc, 2)
        for h in range(24):
            rows.append((day_str(day), day0 + h * 3600, db, ts, bool(autoext[j]),
                         int(alloc[h]), int(used[h]), int(maxb[h]), float(free[h])))
    return pd.DataFrame(rows, columns=list(DB_CAPACITY_SCHEMA))


GENERATORS = {"job_runs": job_runs, "db_capacity": db_capacity}
SCHEMAS = {"job_runs": JOB_RUNS_SCHEMA, "db_capacity": DB_CAPACITY_SCHEMA}


@dataclass(frozen=True)
class Batch:
    table: str
    day: int
    partition: str
    df: pd.DataFrame


def batch(table: str, day: int, seed: int = 7, growth: bool = True) -> Batch:
    return Batch(table, day, day_str(day), GENERATORS[table](day, seed=seed, growth=growth))


# --------------------------------------------------------------------------
# Corruption suite. Each function maps a clean DataFrame to a corrupted copy.
# They model incidents seen in real pipelines: unit changes, partial loads,
# replays, schema-compatible type drift, and broken joins.
# --------------------------------------------------------------------------

def _pick(df: pd.DataFrame, rng: np.random.Generator, frac: float, mask=None) -> np.ndarray:
    idx = np.flatnonzero(np.ones(len(df), bool) if mask is None else np.asarray(mask))
    m = max(1, int(round(frac * len(idx))))
    return rng.choice(idx, size=min(m, len(idx)), replace=False)


def _c_unit_ms(df, rng):
    df["duration_s"] = df["duration_s"] * 1000
    return df


def _c_start_finish_swap(df, rng):
    i = _pick(df, rng, 0.03, df["started_at"].notna())
    s = df.loc[df.index[i], "started_at"].to_numpy()
    df.loc[df.index[i], "started_at"] = df.loc[df.index[i], "finished_at"].to_numpy()
    df.loc[df.index[i], "finished_at"] = s
    return df


def _c_null_burst(df, rng):
    i = _pick(df, rng, 0.10, df["status"] == "success")
    df.loc[df.index[i], "rows_out"] = np.nan
    return df


def _c_status_case(df, rng):
    i = _pick(df, rng, 0.20, df["status"] == "success")
    df.loc[df.index[i], "status"] = "SUCCESS"
    return df


def _c_duplicate_rows(df, rng):
    i = _pick(df, rng, 0.02)
    return pd.concat([df, df.iloc[i]], ignore_index=True)


def _c_partial_load(df, rng):
    keep = rng.uniform(size=len(df)) >= 0.6
    return df.loc[keep].reset_index(drop=True)


def _c_stale_partition(df, rng, col):
    d = _dt.date.fromisoformat(df[col].iloc[0]) - _dt.timedelta(days=1)
    df[col] = d.isoformat()
    return df


def _c_retry_overflow(df, rng):
    i = _pick(df, rng, 0.05, (df["status"] == "failed") | (df["status"] == "success"))
    df.loc[df.index[i], "try_number"] = df.loc[df.index[i], "max_tries"] + 1
    return df


def _c_queue_wait_shift(df, rng):
    df["queue_wait_s"] = df["queue_wait_s"] * 3
    return df


def _c_zeroed_output(df, rng):
    i = _pick(df, rng, 0.15, df["status"] == "success")
    df.loc[df.index[i], "rows_out"] = 0.0
    return df


def _c_used_gt_alloc(df, rng):
    i = _pick(df, rng, 0.05)
    df.loc[df.index[i], "used_bytes"] = (df.loc[df.index[i], "allocated_bytes"] * 1.05).round().astype("int64")
    return df


def _c_free_pct_fraction(df, rng):
    df["free_pct"] = (df["free_pct"] / 100).round(4)
    return df


def _c_used_unit_kib(df, rng):
    df["used_bytes"] = (df["used_bytes"] // 1024).astype("int64")
    return df


def _c_drop_databases(df, rng):
    drop = rng.choice(DBS, size=3, replace=False)
    return df.loc[~df["db_name"].isin(drop)].reset_index(drop=True)


def _c_db_renamed(df, rng):
    victim = rng.choice(DBS)
    df.loc[df["db_name"] == victim, "db_name"] = victim.upper()
    return df


CORRUPTIONS = {
    "job_runs": {
        "unit_ms": _c_unit_ms,
        "start_finish_swap": _c_start_finish_swap,
        "null_burst": _c_null_burst,
        "status_case": _c_status_case,
        "duplicate_rows": _c_duplicate_rows,
        "partial_load": _c_partial_load,
        "stale_partition": lambda df, rng: _c_stale_partition(df, rng, "run_date"),
        "retry_overflow": _c_retry_overflow,
        "queue_wait_shift": _c_queue_wait_shift,
        "zeroed_output": _c_zeroed_output,
    },
    "db_capacity": {
        "used_gt_alloc": _c_used_gt_alloc,
        "free_pct_fraction": _c_free_pct_fraction,
        "used_unit_kib": _c_used_unit_kib,
        "duplicate_rows": _c_duplicate_rows,
        "partial_load": _c_drop_databases,
        "stale_partition": lambda df, rng: _c_stale_partition(df, rng, "snapshot_date"),
        "db_renamed": _c_db_renamed,
    },
}


def corrupt(b: Batch, name: str, seed: int = 7) -> Batch:
    rng = _rng(seed, b.table + ":" + name, b.day, salt=1)
    df = CORRUPTIONS[b.table][name](b.df.copy(), rng)
    return Batch(b.table, b.day, b.partition, df)
