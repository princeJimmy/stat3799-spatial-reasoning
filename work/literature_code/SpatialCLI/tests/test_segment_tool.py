from __future__ import annotations

from unittest.mock import Mock, patch

from agent_framework.tools.segment import SegmentTool


def test_segment_tool_exposes_geometry_without_backend_details() -> None:
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "ok": True,
        "image_size": [1000, 500],
        "result": [
            {
                "bbox_2d": [10, 20, 30, 40],
                "polygon_2d": [[[10, 20], [30, 20], [30, 40]]],
                "score": 0.91,
                "area_pixels": 123,
            }
        ],
    }
    tool = SegmentTool(url="http://segment.test/v1/segment")
    with patch("agent_framework.tools.segment.requests.post", return_value=response):
        result = tool.call(image="/tmp/image.jpg", arguments={"query": "mug"})
    assert result.ok
    assert '"count":1' in result.model_text
    assert '"bbox_2d":[10,20,30,40]' in result.model_text
    assert '"point_2d":[20,30]' in result.model_text
    assert "pixel" not in result.model_text
    assert "score" not in result.model_text
    assert "area_pixels" not in result.model_text


def test_segment_tool_requires_query() -> None:
    result = SegmentTool(url="http://segment.test/v1/segment").call(image="x", arguments={})
    assert not result.ok
