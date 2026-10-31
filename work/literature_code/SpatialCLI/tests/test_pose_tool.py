from __future__ import annotations

from unittest.mock import Mock, patch

from agent_framework.tools.pose import PoseTool


def test_pose_tool_remaps_selected_image_numbers_and_hides_backend() -> None:
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "ok": True,
        "backend": "vggt",
        "result": [
            {
                "from_image": 1,
                "to_image": 2,
                "position": {"direction": "forward-right", "axes": ["+X", "-Z"]},
                "view_rotation": {"direction": "right", "axes": ["+Y"], "dominant_axis": "+Y"},
            }
        ],
    }
    tool = PoseTool(url="http://pose.test/v1/pose")
    with patch("agent_framework.tools.pose.requests.post", return_value=response):
        result = tool.call(
            image=["a.jpg", "c.jpg"],
            arguments={"query": "camera motion"},
            metadata={"image_indices": [1, 3]},
        )
    assert result.ok
    assert '"from_image":1' in result.model_text
    assert '"to_image":3' in result.model_text
    assert '"position":{"direction":"forward-right","axes":["+X","-Z"]}' in result.model_text
    assert "vggt" not in result.model_text


def test_pose_tool_returns_defined_semantic_object_orientation() -> None:
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "ok": True,
        "backend": "orient_anything_v2",
        "result": [
            {
                "image_index": 1,
                "bbox_2d": [100, 200, 700, 900],
                "azimuth_deg": 87,
                "elevation_deg": 12,
                "roll_deg": -4,
                "symmetry_order": 2,
            }
        ],
    }
    tool = PoseTool(url="http://pose.test/v1/pose")
    with patch("agent_framework.tools.pose.requests.post", return_value=response):
        result = tool.call(
            image=["a.jpg"],
            arguments={"query": "red car"},
            metadata={"image_indices": [3]},
        )
    assert result.ok
    assert '"image_index":3' in result.model_text
    assert '"visible_side":"right"' in result.model_text
    assert '"facing_direction_camera":"left"' in result.model_text
    assert '"repeat_every_degrees":180' in result.model_text
    assert "azimuth_deg" not in result.model_text
    assert "elevation_deg" not in result.model_text
