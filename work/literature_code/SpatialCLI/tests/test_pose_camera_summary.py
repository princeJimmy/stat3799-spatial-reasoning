from __future__ import annotations

import numpy as np

from pose_server.wrapper import compact_camera_motion


def test_compact_camera_motion_separates_position_and_view_rotation() -> None:
    extrinsics = np.asarray(
        [
            [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]],
            [[1, 0, 0, -1], [0, 1, 0, 0], [0, 0, 1, -1]],
        ],
        dtype=np.float32,
    )

    assert compact_camera_motion(extrinsics) == [
        {
            "from_image": 1,
            "to_image": 2,
            "position": {"direction": "forward-right", "axes": ["+X", "-Z"]},
            "view_rotation": {"direction": "none", "axes": [], "dominant_axis": "none"},
        }
    ]


def test_compact_camera_motion_marks_negligible_translation() -> None:
    extrinsic = np.asarray([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]], dtype=np.float32)
    result = compact_camera_motion(np.stack([extrinsic, extrinsic]))

    assert result[0]["position"] == {"direction": "same-position", "axes": []}
