"""A small, closed constraint language and its evaluator.

Every constraint maps a batch (a DataFrame plus its partition value) to a
non-negative score. Row-level constraints score the fraction of applicable
rows that violate them; batch-level statistics (used by the profiler) score
the statistic itself. A detector later compares each score to a threshold
calibrated on clean history.

The language is deliberately closed: an LLM may only emit these kinds, every
field is validated, and anything malformed is rejected before it ever runs.
No free-form code from a model is executed.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

ROW_KINDS = {"not_null", "range", "in_set", "compare", "equals_expr", "partition_match"}
BATCH_KINDS = {"unique", "row_count", "null_rate", "mean_z", "row_count_z"}
KINDS = ROW_KINDS | BATCH_KINDS
CMP_OPS = {"==", "!=", ">=", "<=", ">", "<"}
WHERE_OPS = CMP_OPS | {"in", "not_in", "is_null", "not_null"}
ARITH = {"sub", "add", "mul", "div"}


class ConstraintError(ValueError):
    pass


def _cols(c: dict) -> set[str]:
    out = set()
    for key in ("column", "left", "right", "a", "b"):
        if key in c and isinstance(c[key], str):
            out.add(c[key])
    for key in ("columns",):
        out.update(c.get(key, []))
    for w in c.get("where", []) or []:
        out.add(w.get("column"))
    return out


def validate(c: dict, columns: set[str]) -> None:
    """Raise ConstraintError if the constraint is malformed for this table."""
    kind = c.get("kind")
    if kind not in KINDS:
        raise ConstraintError(f"unknown kind {kind!r}")
    missing = {x for x in _cols(c) if x not in columns}
    if missing:
        raise ConstraintError(f"unknown columns {sorted(missing)}")
    if kind == "compare" and c.get("op") not in CMP_OPS:
        raise ConstraintError(f"bad op {c.get('op')!r}")
    if kind == "equals_expr" and c.get("op") not in ARITH:
        raise ConstraintError(f"bad arithmetic op {c.get('op')!r}")
    if kind == "in_set" and not isinstance(c.get("values"), list):
        raise ConstraintError("in_set needs a values list")
    if kind == "unique" and not c.get("columns"):
        raise ConstraintError("unique needs columns")
    for w in c.get("where", []) or []:
        if w.get("op") not in WHERE_OPS:
            raise ConstraintError(f"bad where op {w.get('op')!r}")


def _cmp(x: pd.Series, op: str, y: Any) -> pd.Series:
    if op == "==":
        return x == y
    if op == "!=":
        return x != y
    if op == ">=":
        return x >= y
    if op == "<=":
        return x <= y
    if op == ">":
        return x > y
    if op == "<":
        return x < y
    raise ConstraintError(op)


def _where_mask(df: pd.DataFrame, where) -> pd.Series:
    m = pd.Series(True, index=df.index)
    for w in where or []:
        col, op = df[w["column"]], w["op"]
        if op == "in":
            m &= col.isin(w["value"])
        elif op == "not_in":
            m &= ~col.isin(w["value"])
        elif op == "is_null":
            m &= col.isna()
        elif op == "not_null":
            m &= col.notna()
        else:
            m &= _cmp(col, op, w["value"]).fillna(False).astype(bool)
    return m


def _frac(viol: pd.Series, applicable: pd.Series) -> float:
    n = int(applicable.sum())
    if n == 0:
        return 0.0
    return float((viol & applicable).sum()) / n


def score(c: dict, df: pd.DataFrame, partition: str | None = None) -> float:
    kind = c["kind"]
    if len(df) == 0:
        return float("inf") if kind in {"row_count", "row_count_z"} else 0.0
    m = _where_mask(df, c.get("where"))

    if kind == "not_null":
        return _frac(df[c["column"]].isna(), m)

    if kind == "range":
        x = pd.to_numeric(df[c["column"]], errors="coerce")
        app = m & x.notna()
        viol = pd.Series(False, index=df.index)
        if c.get("min") is not None:
            viol |= x < c["min"]
        if c.get("max") is not None:
            viol |= x > c["max"]
        return _frac(viol, app)

    if kind == "in_set":
        x = df[c["column"]]
        app = m & x.notna()
        return _frac(~x.isin(c["values"]), app)

    if kind == "compare":
        x, y = df[c["left"]], df[c["right"]]
        y = y * c.get("right_scale", 1) + c.get("right_offset", 0)
        app = m & x.notna() & y.notna()
        return _frac(~_cmp(x, c["op"], y).fillna(True).astype(bool), app)

    if kind == "equals_expr":
        a, b = df[c["a"]].astype(float), df[c["b"]].astype(float)
        expr = {"sub": a - b, "add": a + b, "mul": a * b,
                "div": a / b.replace(0, np.nan)}[c["op"]] * c.get("scale", 1)
        x = df[c["column"]].astype(float)
        app = m & x.notna() & expr.notna()
        tol = c.get("tol_abs", 0) + c.get("tol_rel", 0) * expr.abs()
        return _frac((x - expr).abs() > tol + 1e-9, app)

    if kind == "partition_match":
        return _frac(df[c["column"]].astype(str) != str(partition), m)

    if kind == "unique":
        sub = df.loc[m, c["columns"]]
        return float(sub.duplicated().sum()) / max(1, len(sub))

    if kind == "row_count":
        n = len(df)
        lo, hi = c.get("min"), c.get("max")
        s = 0.0
        if lo:
            s += max(0.0, (lo - n) / lo)
        if hi:
            s += max(0.0, (n - hi) / hi)
        return s

    if kind == "null_rate":
        return float(df.loc[m, c["column"]].isna().mean()) if m.any() else 0.0

    if kind == "mean_z":
        x = pd.to_numeric(df.loc[m, c["column"]], errors="coerce").dropna()
        if len(x) == 0:
            return 0.0
        return abs(float(x.mean()) - c["mu"]) / max(c["sd"], 1e-12)

    if kind == "row_count_z":
        return abs(len(df) - c["mu"]) / max(c["sd"], 1e-12)

    raise ConstraintError(kind)
