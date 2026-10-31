from __future__ import annotations

from locate_fusion_server.server import box_containment, box_iou, fuse_items, normalize_items


def _item(box, score=1.0, source="locateanything"):
    return {
        "bbox": box,
        "point": [(box[0] + box[2]) // 2, (box[1] + box[3]) // 2],
        "label": "mug",
        "score": score,
        "sources": [source],
    }


def test_box_geometry() -> None:
    assert box_iou([0, 0, 100, 100], [0, 0, 100, 100]) == 1.0
    assert box_iou([0, 0, 100, 100], [200, 200, 300, 300]) == 0.0
    assert box_containment([0, 0, 100, 100], [20, 20, 80, 80]) == 1.0


def test_backend_coordinates_are_clamped() -> None:
    rows = normalize_items(
        {"result": {"items": [{"bbox": [-1, 0, 1000, 1002]}]}},
        "groundingdino_swinb",
    )
    assert rows[0]["bbox"] == [0, 0, 999, 999]


def test_cross_backend_matches_are_fused() -> None:
    rows = fuse_items(
        [_item([100, 100, 300, 300])],
        [_item([110, 110, 310, 310], 0.8, "groundingdino_swinb")],
        match_iou=0.5,
        dedup_iou=0.75,
    )
    assert len(rows) == 1
    assert rows[0]["bbox"] == [103, 103, 303, 303]
    assert rows[0]["sources"] == ["locateanything", "groundingdino_swinb"]
