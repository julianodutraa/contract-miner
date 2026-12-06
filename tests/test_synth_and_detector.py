import numpy as np

from contract_miner.detector import Detector
from contract_miner.experiment import CAL, batches, build, load_proposals
from contract_miner.feedback import evidence
from contract_miner.synth import CORRUPTIONS, SCHEMAS, batch, corrupt


def test_generation_is_deterministic():
    a, b = batch("job_runs", 42).df, batch("job_runs", 42).df
    assert a.equals(b)


def test_clean_partitions_satisfy_true_invariants():
    for d in (0, 100, 239):
        j = batch("job_runs", d).df
        ran = j["started_at"].notna()
        assert (j.loc[ran, "finished_at"] >= j.loc[ran, "started_at"]).all()
        assert (j["try_number"] <= j["max_tries"]).all()
        assert j["run_id"].is_unique
        c = batch("db_capacity", d).df
        assert (c["used_bytes"] <= c["allocated_bytes"]).all()
        free = 100 * (c["allocated_bytes"] - c["used_bytes"]) / c["allocated_bytes"]
        assert np.allclose(free, c["free_pct"], atol=0.01)


def test_every_corruption_changes_the_partition():
    for table, cs in CORRUPTIONS.items():
        b = batch(table, 200)
        for name in cs:
            assert not corrupt(b, name).df.equals(b.df), (table, name)


def test_calibrated_threshold_is_max_of_calibration_scores():
    cal = batches("job_runs", tuple(CAL))
    d = Detector("t", [{"id": "x", "kind": "range", "column": "try_number", "min": 1}])
    d.validate(set(SCHEMAS["job_runs"])).calibrate(cal)
    assert d.thresholds["x"] > 0  # skipped runs have try_number 0
    assert not any(d.alarm(b) for b in cal)  # in-sample never exceeds its own max


def test_llm_v1_wrong_beliefs_are_found_from_clean_data_only():
    cal = batches("job_runs", tuple(CAL))
    d = Detector("v1", load_proposals("v1")["job_runs"]).validate(set(SCHEMAS["job_runs"])).calibrate(cal)
    ev = evidence(d, cal)
    assert [x["id"] for x in ev["falsified"]] == ["llm.try_number_min"]
    assert ev["falsified"][0]["example_violating_row"]["try_number"] == 0
    assert ev["vacuous"] == ["llm.passthrough_rows_equal"]


def test_repaired_contract_has_no_falsified_constraints():
    for table in ("job_runs", "db_capacity"):
        cal = batches(table, tuple(CAL))
        d = Detector("v2", load_proposals("v2")[table]).validate(set(SCHEMAS[table])).calibrate(cal)
        assert d.falsified() == [] and d.rejected == []


def test_headline_result_union_catches_semantic_and_statistical_faults():
    dets = build("db_capacity")
    b = batches("db_capacity", (200,))[0]
    assert not dets["union"].alarm(b)
    assert dets["profiler"].alarm(b)  # the static profiler drowns in growth
    assert dets["union"].alarm(corrupt(b, "used_gt_alloc"))   # semantic invariant
    assert dets["union"].alarm(corrupt(b, "used_unit_kib"))   # statistical level shift
    assert not dets["profiler_seasonal"].alarm(corrupt(b, "stale_partition"))
    assert dets["llm_v2"].alarm(corrupt(b, "stale_partition"))
