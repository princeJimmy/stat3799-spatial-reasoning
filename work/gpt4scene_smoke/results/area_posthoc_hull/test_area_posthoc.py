"""Offline checks for the room-size post-hoc control."""
import math
from pathlib import Path

import pytest

import area_posthoc as a


def test_official_mra_and_worst_case():
    assert a.mra("10", 10) == 1.0
    assert a.mra("10.6", 10) == pytest.approx(0.9)  # within 10% but not 5%
    assert a.mra("16", 10) == pytest.approx(0.0)
    assert a.mra("", 10) == 0.0
    assert a.mra(None, 10) == 0.0
    assert a.number("39.5") == 39.5 and a.number("") is None and a.number(None) is None


def test_coefficient_is_the_median_log_ratio():
    rows = [dict(qid=i, scene=f"s{i}", estimate=x, reference=1.0) for i, x in enumerate((2.0, 4.0, 8.0))]
    assert a.coefficient(rows) == pytest.approx(0.25)


def test_leave_one_scene_out_drops_the_whole_scene():
    rows = [dict(qid=1, scene="A", estimate=2.0, reference=1.0),
            dict(qid=2, scene="A", estimate=100.0, reference=1.0),
            dict(qid=3, scene="B", estimate=4.0, reference=1.0),
            dict(qid=4, scene="C", estimate=8.0, reference=1.0)]
    corrected = a.loso(rows)
    assert corrected[1] == pytest.approx(2.0 / math.sqrt(32))  # fitted on B and C only
    assert corrected[3] == pytest.approx(4.0 * math.exp(-math.log(8.0)))  # median of log 2, log 100, log 8


def test_committed_results_reproduce():
    pytest.importorskip("pyarrow")
    if not Path(a.default_reference()).exists():
        pytest.skip("local VSI-Bench reference table not available")
    files = a.outputs(a.analyze())
    for name, text in files.items():
        assert (a.HERE / name).read_text(encoding="utf-8") == text, name
