"""Experiment protocol shared by the evaluation, the demo and the tests.

Timeline per table (one partition per day):
  days   0..119  FIT   profiler learns ranges, enums, means from these
  days 120..179  CAL   every detector calibrates thresholds here (split conformal)
  days 180..239  TEST  clean false alarms are counted here, and every corruption
                       is injected into each of these partitions
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .detector import Detector
from .profiler import SeasonalProfiler, Union, profile
from .synth import CORRUPTIONS, SCHEMAS, batch, corrupt

FIT = range(0, 120)
CAL = range(120, 180)
TEST = range(180, 240)
ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=None)
def batches(table: str, days: tuple, growth: bool = True, seed: int = 7):
    return tuple(batch(table, d, seed=seed, growth=growth) for d in days)


def load_proposals(version: str) -> dict:
    with open(ROOT / "llm" / f"proposals_{version}.json") as f:
        raw = json.load(f)
    return {t: [dict(c, id=f"llm.{c['id']}") for c in cs] for t, cs in raw.items()}


def build(table: str, versions=("v1", "v2"), growth: bool = True, seed: int = 7) -> dict[str, Detector]:
    fit = batches(table, tuple(FIT), growth, seed)
    cal = batches(table, tuple(CAL), growth, seed)
    cols = set(SCHEMAS[table])
    dets = {"profiler": Detector("profiler", profile(table, [b.df for b in fit]))}
    for v in versions:
        path = ROOT / "llm" / f"proposals_{v}.json"
        if path.exists():
            dets[f"llm_{v}"] = Detector(f"llm_{v}", load_proposals(v)[table])
    for d in dets.values():
        d.validate(cols).calibrate(cal)
    hist = lambda d: batches(table, (d,), growth, seed)[0]  # noqa: E731
    dets["profiler_seasonal"] = SeasonalProfiler(table, hist, dets["profiler"].constraints).calibrate(cal, fit)
    last = [k for k in dets if k.startswith("llm_")]
    if last:
        dets["union"] = Union("union", dets["profiler_seasonal"], dets[last[-1]])
    return dets


def detector_for_day(dets: dict, name: str, table: str, day: int, growth=True, seed=7):
    return dets[name]


def false_alarm_rate(dets: dict, name: str, table: str, growth: bool = True, seed: int = 7) -> float:
    test = batches(table, tuple(TEST), growth, seed)
    return sum(detector_for_day(dets, name, table, b.day, growth, seed).alarm(b) for b in test) / len(test)


def detection_rates(dets: dict, names: list[str], table: str, seed: int = 7) -> dict:
    test = batches(table, tuple(TEST), True, seed)
    out = {}
    for cname in CORRUPTIONS[table]:
        bad = [corrupt(b, cname, seed) for b in test]
        out[cname] = {n: sum(detector_for_day(dets, n, table, x.day, True, seed).alarm(x)
                             for x in bad) / len(bad) for n in names}
    return out
