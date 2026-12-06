import math

import pandas as pd
import pytest

from contract_miner.dsl import ConstraintError, score, validate

DF = pd.DataFrame({
    "a": [1.0, 2.0, None, 4.0],
    "b": [1.0, 1.0, 1.0, 5.0],
    "s": ["x", "y", "x", "z"],
    "d": ["2026-01-01"] * 4,
})
COLS = set(DF.columns)


def test_not_null_counts_nulls():
    assert score({"kind": "not_null", "column": "a"}, DF) == 0.25


def test_range_skips_nulls():
    assert score({"kind": "range", "column": "a", "min": 0, "max": 3}, DF) == pytest.approx(1 / 3)


def test_in_set():
    assert score({"kind": "in_set", "column": "s", "values": ["x", "y"]}, DF) == 0.25


def test_compare_with_scale_and_where():
    c = {"kind": "compare", "left": "a", "op": ">=", "right": "b",
         "where": [{"column": "s", "op": "in", "value": ["x", "z"]}]}
    # rows with s in {x,z}: a=1>=1 ok, a=None skipped, a=4>=5 violates
    assert score(c, DF) == 0.5


def test_equals_expr_tolerance():
    df = pd.DataFrame({"d": [10.0, 10.5, 13.0], "f": [20.0, 20.0, 20.0], "s": [10.0, 10.0, 10.0]})
    c = {"kind": "equals_expr", "column": "d", "a": "f", "op": "sub", "b": "s", "tol_abs": 1.0}
    assert score(c, df) == pytest.approx(1 / 3)


def test_partition_match_and_unique():
    assert score({"kind": "partition_match", "column": "d"}, DF, "2026-01-01") == 0.0
    assert score({"kind": "partition_match", "column": "d"}, DF, "2026-01-02") == 1.0
    assert score({"kind": "unique", "columns": ["s"]}, DF) == 0.25


def test_empty_partition_is_infinite_for_row_count():
    assert math.isinf(score({"kind": "row_count", "min": 1}, DF.iloc[:0]))


def test_where_that_selects_nothing_never_fires():
    c = {"kind": "compare", "left": "a", "op": "==", "right": "b",
         "where": [{"column": "s", "op": "in", "value": []}]}
    assert score(c, DF) == 0.0


@pytest.mark.parametrize("bad", [
    {"kind": "exec", "code": "rm -rf"},
    {"kind": "not_null", "column": "nope"},
    {"kind": "compare", "left": "a", "op": "~", "right": "b"},
    {"kind": "in_set", "column": "s", "values": "x"},
])
def test_validation_rejects_malformed(bad):
    with pytest.raises(ConstraintError):
        validate(bad, COLS)
