from __future__ import annotations

from unittest.mock import Mock, patch

from agent_framework.tools.depth import DepthTool


def response(body):
    value = Mock()
    value.raise_for_status.return_value = None
    value.json.return_value = body
    return value


def test_depth_metric_accepts_arbitrary_number_of_points() -> None:
    tool = DepthTool(relative_url="relative", metric_url="metric", backend="metric")
    body = {"ok": True, "points": [{"depth_m": 1.2}, {"depth_m": 3.4}, {"depth_m": 5.6}]}
    with patch("agent_framework.tools.depth.requests.post", return_value=response(body)):
        result = tool.call(image="image.jpg", arguments={"points": [[1, 2], [3, 4], [5, 6]]})
    assert result.ok
    assert result.model_text.count("depth_m") == 3


def test_depth_both_combines_values_by_point() -> None:
    tool = DepthTool(relative_url="relative", metric_url="metric", backend="both")
    relative = response({"ok": True, "points": [{"depth": 100}, {"depth": 900}]})
    metric = response({"ok": True, "points": [{"depth_m": 1.0}, {"depth_m": 4.0}]})
    with patch("agent_framework.tools.depth.requests.post", side_effect=[relative, metric]):
        result = tool.call(image="image.jpg", arguments={"points": [[1, 2], [3, 4]]})
    assert result.ok
    assert '"depth":100.0' in result.model_text
    assert '"depth_m":4.0' in result.model_text
