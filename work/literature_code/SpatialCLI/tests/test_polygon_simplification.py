from __future__ import annotations

import cv2
import numpy as np

from segment_server.wrapper import mask_to_polygons


def test_rectangle_uses_four_vertices_at_high_iou() -> None:
    mask = np.zeros((200, 300), dtype=np.uint8)
    cv2.rectangle(mask, (30, 40), (260, 170), 1, thickness=-1)
    polygons, stats = mask_to_polygons(mask, max_vertices=16, min_component_area=1, target_iou=0.97)
    assert len(polygons) == 1
    assert len(polygons[0]) == 4
    assert stats["polygon_iou"] >= 0.97


def test_circle_minimizes_vertices_subject_to_iou() -> None:
    mask = np.zeros((240, 240), dtype=np.uint8)
    cv2.circle(mask, (120, 120), 85, 1, thickness=-1)
    polygons, stats = mask_to_polygons(mask, max_vertices=16, min_component_area=1, target_iou=0.97)
    assert 4 < len(polygons[0]) <= 16
    assert stats["polygon_iou"] >= 0.97
