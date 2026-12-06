"""Turn calibration evidence into a repair prompt for the model that wrote a contract.

Two failure modes are reported back: constraints that clean history violates
(the belief was wrong or over-general) and constraints whose `where` clause
never selects a row (they can never fire). Each falsified constraint comes with
its worst violation rate and one concrete violating row, which is what a human
reviewer would also need to fix it.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from .dsl import _where_mask, score
from .detector import Detector

ROW_LEVEL = {"not_null", "range", "in_set", "compare", "equals_expr", "partition_match"}


def vacuous(det: Detector, batches) -> list[str]:
    out = []
    for c in det.constraints:
        if c.get("where") and all(not _where_mask(b.df, c["where"]).any() for b in batches):
            out.append(c["id"])
    return out


def _example_row(c: dict, b) -> dict | None:
    """Return one row of batch b that violates row-level constraint c."""
    df = b.df
    for i in range(len(df)):
        if score(c, df.iloc[[i]], b.partition) > 0:
            row = df.iloc[i].to_dict()
            return {k: (None if isinstance(v, float) and np.isnan(v) else v) for k, v in row.items()}
    return None


def evidence(det: Detector, batches) -> dict:
    fals = det.falsified()
    by_id = {c["id"]: c for c in det.constraints}
    items = []
    for cid in fals:
        c = by_id[cid]
        scores = det.calib_scores[cid]
        worst = int(np.argmax(scores))
        ex = _example_row(c, batches[worst]) if c["kind"] in ROW_LEVEL else None
        items.append({
            "id": cid, "constraint": c,
            "partitions_violated": int(sum(s > 0 for s in scores)),
            "partitions_checked": len(scores),
            "max_violation_rate": round(float(max(scores)), 4),
            "example_violating_row": ex,
        })
    return {"falsified": items, "vacuous": vacuous(det, batches)}


def repair_prompt(evid: dict[str, dict]) -> str:
    return (
        "Your contract was validated against 60 clean, known good daily partitions of each table.\n"
        "Below is the evidence. 'falsified' lists constraints that clean data violates, with the\n"
        "worst violation rate and one violating row. 'vacuous' lists constraints whose where\n"
        "clause matched no row in any partition, so they can never fire.\n\n"
        + json.dumps(evid, indent=1, default=str)
        + "\n\nReturn the full revised contract for both tables, in the same JSON format and the same\n"
        "constraint language as before, with nothing before or after the JSON. Fix or drop what the\n"
        "evidence shows is wrong, keep what it does not contradict, and add constraints if the evidence\n"
        "teaches you something new about the data. Do not encode exact magnitudes that will grow."
    )
