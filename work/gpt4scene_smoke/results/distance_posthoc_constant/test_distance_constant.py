"""Offline checks for the constant-estimate comparison on distance questions."""
from pathlib import Path

import pytest

import distance_constant as d


def test_constant_is_the_development_median():
    value, n = d.constant_estimate()
    assert n == 83 and abs(value - 1.9) < 1e-12


def test_choice_skips_zero_distances_and_uses_a_log_scale():
    cands = [dict(distance=0.0), dict(distance=1.0), dict(distance=4.0)]
    assert d.fusion.choose_candidate(cands, 1.9)["distance"] == 1.0  # |log 1.9| < |log(4/1.9)|
    assert d.fusion.choose_candidate(cands, 2.1)["distance"] == 4.0
    assert d.fusion.choose_candidate(cands, None) is None


def test_committed_results_reproduce():
    pytest.importorskip("pyarrow")
    if not Path(d.ap.default_reference()).exists():
        pytest.skip("local VSI-Bench reference table not available")
    for name, text in d.outputs(d.analyze()).items():
        assert (d.HERE / name).read_text(encoding="utf-8") == text, name
