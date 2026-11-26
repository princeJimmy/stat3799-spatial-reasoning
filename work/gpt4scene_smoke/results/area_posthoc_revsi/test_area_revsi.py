"""Offline checks for the ReVSI room-area re-scoring."""
import json
import os
from pathlib import Path

import pytest

import area_revsi as r


def test_shoelace_and_simple_polygons():
    square = [[0, 0], [2, 0], [2, 2], [0, 2]]
    assert r.shoelace(square) == 4.0
    assert r.shoelace([[0, 0, 1], [3, 0, 1], [0, 4, 1]]) == 6.0  # a third coordinate is ignored
    assert r.is_simple(square)
    assert not r.is_simple([[0, 0], [2, 2], [2, 0], [0, 2]])  # a bow tie crosses itself


def test_extract_prefers_the_same_scan_and_keeps_missing_boundaries():
    annotation = [
        dict(dataset="ScanNetv2", scene_id="scene0001_01", scene_area_type="all_room",
             scene_area_2d_polygon=[[0, 0], [1, 0], [1, 1], [0, 1]]),
        dict(dataset="ScanNetv2", scene_id="scene0001_00", scene_area_type="single_room",
             scene_area_2d_polygon=[[0, 0], [3, 0], [3, 1], [0, 1]]),
        dict(dataset="ARKitScenes", scene_id="scene0001_00", scene_area_2d_polygon=[[0, 0], [9, 0], [9, 9]]),
        dict(dataset="ScanNetv2", scene_id="scene0002_00"),
    ]
    rows = [json.loads(x) for x in r.extract(annotation, ["scene0001_00", "scene0002_00"]).splitlines()]
    assert rows == [["scene0001_00", "scene0001_00", "exact", "single_room", 3.0, 4, True],
                    ["scene0001_00", "scene0001_01", "same_room", "all_room", 1.0, 4, True],
                    ["scene0002_00", "scene0002_00", "exact", None, None, 0, None]]


def test_committed_area_table_matches_the_revsi_page():
    table = r.areas()  # checks the recorded digest
    assert round(r.pick(table, "scene0441_00", "exact")["area"], 1) == 9.9
    assert r.pick(table, "scene0088_01", "exact") is None
    assert round(r.pick(table, "scene0088_01", "room")["area"], 1) == 29.2


def test_area_table_rebuilds_from_the_revsi_file():
    path = os.environ.get("REVSI_3D_ANNOTATION")
    if not path or not Path(path).exists():
        pytest.skip("set REVSI_3D_ANNOTATION to a local copy of ReVSI metadata/3d_annotation.json")
    assert r.check_extract(path) == 0


def test_committed_results_reproduce():
    pytest.importorskip("pyarrow")
    if not Path(r.ap.default_reference()).exists():
        pytest.skip("local VSI-Bench reference table not available")
    for name, text in r.outputs(r.analyze()).items():
        assert (r.HERE / name).read_text(encoding="utf-8") == text, name
