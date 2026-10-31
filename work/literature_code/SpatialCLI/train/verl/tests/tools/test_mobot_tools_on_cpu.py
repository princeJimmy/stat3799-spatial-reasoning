# Copyright 2026 Bytedance Ltd. and/or its affiliates
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import asyncio
from types import SimpleNamespace

from verl.tools.mobot_tools import MoBotLocateTool, image_paths, select_images


def test_image_paths_and_selection_preserve_one_based_order():
    agent_data = SimpleNamespace(
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": "/tmp/a.png"},
                    {"type": "image", "image": "file:///tmp/b.png"},
                    {"type": "text", "text": "question"},
                ],
            }
        ]
    )
    images = image_paths(agent_data)
    assert images == ["/tmp/a.png", "/tmp/b.png"]
    assert select_images(images, [2, 1, 2]) == (["/tmp/b.png", "/tmp/a.png"], [2, 1])


def test_multi_image_locate_merges_results(monkeypatch):
    tool = object.__new__(MoBotLocateTool)
    tool.name = "query_locate"
    tool.timeout = 1
    tool.url = "unused"

    def fake_call(image, arguments):
        return {"count": 1, "result": [{"bbox_2d": [1, 2, 3, 4], "point_2d": [2, 3]}]}

    monkeypatch.setattr(tool, "call_one", fake_call)
    agent_data = SimpleNamespace(
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": "/tmp/a.png"},
                    {"type": "image", "image": "/tmp/b.png"},
                ],
            }
        ]
    )
    response, reward, metrics = asyncio.run(
        tool.execute("instance", {"query": "mug", "image_indices": [2, 1]}, agent_data=agent_data)
    )
    assert reward == 0.0
    assert metrics["ok"] is True
    assert '"image_index":2' in response.text
    assert '"image_index":1' in response.text


def test_tool_failure_becomes_observation(monkeypatch):
    tool = object.__new__(MoBotLocateTool)
    tool.name = "query_locate"
    monkeypatch.setattr(tool, "call_one", lambda *_: (_ for _ in ()).throw(TimeoutError("late")))
    agent_data = SimpleNamespace(
        messages=[{"role": "user", "content": [{"type": "image", "image": "/tmp/a.png"}]}]
    )
    response, reward, metrics = asyncio.run(tool.execute("instance", {"query": "mug"}, agent_data=agent_data))
    assert reward == 0.0
    assert metrics["ok"] is False
    assert "TimeoutError" in response.text


def test_invalid_tool_arguments_become_observation():
    tool = object.__new__(MoBotLocateTool)
    tool.name = "query_locate"
    agent_data = SimpleNamespace(
        messages=[{"role": "user", "content": [{"type": "image", "image": "/tmp/a.png"}]}]
    )
    response, reward, metrics = asyncio.run(tool.execute("instance", {"query": ""}, agent_data=agent_data))
    assert reward == 0.0
    assert metrics["ok"] is False
    assert '"error":"missing_query"' in response.text


def test_tool_server_error_becomes_observation(monkeypatch):
    tool = object.__new__(MoBotLocateTool)
    tool.name = "query_locate"
    monkeypatch.setattr(tool, "post", lambda *_: {"ok": False, "error": "backend_unavailable"})
    agent_data = SimpleNamespace(
        messages=[{"role": "user", "content": [{"type": "image", "image": "/tmp/a.png"}]}]
    )
    response, reward, metrics = asyncio.run(tool.execute("instance", {"query": "mug"}, agent_data=agent_data))
    assert reward == 0.0
    assert metrics["ok"] is False
    assert "backend_unavailable" in response.text
