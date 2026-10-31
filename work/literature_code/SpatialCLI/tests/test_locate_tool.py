from __future__ import annotations

from unittest.mock import Mock, patch

from agent_framework.tools.locate import LocateTool


def test_locate_tool_returns_all_instances_without_backend_details() -> None:
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "ok": True,
        "result": {
            "items": [
                {"bbox": [10, 20, 30, 40], "point": [20, 30], "label": "mug"},
                {"bbox": [50, 60, 90, 100], "point": [70, 80], "label": "mug"},
            ]
        },
        "request": {"image_size": [1000, 500]},
        "model_output": {"raw_answer": "hidden"},
    }
    tool = LocateTool(url="http://locate.test/v1/grounding/locate")
    with patch("agent_framework.tools.locate.requests.post", return_value=response) as post:
        result = tool.call(image="/tmp/image.jpg", arguments={"query": "mug"})
    assert result.ok
    assert '"count":2' in result.model_text
    assert result.model_text.count("bbox_2d") == 2
    assert "pixel" not in result.model_text
    assert "raw_answer" not in result.model_text
    assert post.call_args.kwargs["json"]["prompt_type"] == "box_multi"


def test_locate_tool_requires_query() -> None:
    result = LocateTool(url="http://locate.test").call(image="x", arguments={})
    assert not result.ok
