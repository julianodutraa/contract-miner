"""Split-conformal thresholds for a family of constraints.

For each constraint c we hold out n clean calibration partitions and set the
threshold to the maximum calibration score, tau_c = max_i s_c(B_i). If the
calibration partitions and a new clean partition are exchangeable, the rank of
the new score among the n+1 is uniform, so

    P( s_c(B_new) > tau_c ) <= 1 / (n + 1)

and, by a union bound over K constraints, the batch level false alarm rate of
the whole detector is at most K / (n + 1). The bound is conservative but it is
a real guarantee, and its assumption (exchangeability) is exactly what slow
organic growth violates. The evaluation measures both regimes.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .dsl import ConstraintError, score, validate


@dataclass
class Detector:
    name: str
    constraints: list[dict]
    thresholds: dict[str, float] = field(default_factory=dict)
    rejected: list[tuple[str, str]] = field(default_factory=list)
    calib_scores: dict[str, list[float]] = field(default_factory=dict)

    def validate(self, columns: set[str]) -> "Detector":
        ok = []
        for c in self.constraints:
            try:
                validate(c, columns)
                ok.append(c)
            except ConstraintError as e:
                self.rejected.append((c.get("id", "?"), str(e)))
        self.constraints = ok
        return self

    def calibrate(self, batches) -> "Detector":
        self.calib_scores = {c["id"]: [score(c, b.df, b.partition) for b in batches]
                             for c in self.constraints}
        self.thresholds = {k: max(v) for k, v in self.calib_scores.items()}
        self.n_calib = len(batches)
        return self

    def falsified(self) -> list[str]:
        """Constraints that clean history already violates: beliefs that were wrong
        (they survive only as soft checks with a learned tolerance)."""
        return [c["id"] for c in self.constraints
                if c["kind"] in {"not_null", "range", "in_set", "compare", "equals_expr",
                                 "partition_match", "unique"}
                and self.thresholds[c["id"]] > 0]

    def fired(self, b) -> list[tuple[str, float, float]]:
        out = []
        for c in self.constraints:
            s = score(c, b.df, b.partition)
            t = self.thresholds[c["id"]]
            if s > t + 1e-12:
                out.append((c["id"], s, t))
        return out

    def alarm(self, b) -> bool:
        return bool(self.fired(b))

    def bound(self) -> float:
        return min(1.0, len(self.constraints) / (self.n_calib + 1))


def union(name: str, *dets: Detector) -> Detector:
    d = Detector(name, [c for x in dets for c in x.constraints])
    d.thresholds = {k: v for x in dets for k, v in x.thresholds.items()}
    d.calib_scores = {k: v for x in dets for k, v in x.calib_scores.items()}
    d.n_calib = dets[0].n_calib
    return d


def report(b, det: Detector) -> pd.DataFrame:
    rows = [{"constraint": i, "score": s, "threshold": t} for i, s, t in det.fired(b)]
    return pd.DataFrame(rows, columns=["constraint", "score", "threshold"])
