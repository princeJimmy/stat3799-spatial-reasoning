from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
for server_dir in (
    "locate",
    "depth",
    "segment",
    "pose",
):
    sys.path.insert(0, str(ROOT / "tool_servers" / server_dir))


def _image(path: Path, color: tuple[int, int, int]) -> str:
    Image.new("RGB", (8, 6), color).save(path)
    return str(path)


def test_locateanything_ram_disk_and_parameter_cache(monkeypatch, tmp_path: Path) -> None:
    from grounding_server.locate_wrapper import LocateAnythingRuntime, RuntimeConfig
    from grounding_server.schemas import LocateRequest

    image = _image(tmp_path / "image.png", (20, 40, 60))
    model = tmp_path / "model"
    model.mkdir()
    (model / "config.json").write_text("{}", encoding="utf-8")
    locate_root = tmp_path / "locateanything"
    runtime_dir = locate_root / "scripts" / "common"
    runtime_dir.mkdir(parents=True)
    (runtime_dir / "locateanything_runtime.py").write_text("", encoding="utf-8")
    calls = []

    def fake_predict(_worker, _image_value, prompt, **kwargs):
        calls.append((prompt, kwargs["temperature"]))
        return {
            "answer": '<ref>cup</ref><box>[[100,200,300,400]]</box>',
            "latency_s": 1.0,
            "generation_config": kwargs,
            "parsed": {"boxes": [{"x1_norm": 100, "y1_norm": 200, "x2_norm": 300, "y2_norm": 400}], "points": []},
            "image_size": [8, 6],
        }

    config = RuntimeConfig(locate_root=locate_root, model=model, cache_dir=tmp_path / "cache", cache_size=1)
    runtime = LocateAnythingRuntime(config)
    runtime.worker = {}
    monkeypatch.setattr(runtime, "_predict", fake_predict)
    request = LocateRequest(image=image, phrase="cup", prompt_type="box_multi", do_sample=False, temperature=0.0)
    first = runtime.locate(request)
    second = runtime.locate(request.model_copy(update={"request_id": "new-request"}))
    assert not first.cached and second.cached
    assert first.result == second.result
    assert second.request.id == "new-request"
    assert second.timing.model_ms == 0.0
    assert len(calls) == 1

    changed = runtime.locate(request.model_copy(update={"temperature": 0.1}))
    assert not changed.cached and len(calls) == 2

    runtime2 = LocateAnythingRuntime(config)
    runtime2.worker = {}
    monkeypatch.setattr(runtime2, "_predict", fake_predict)
    disk = runtime2.locate(request)
    assert disk.cached and disk.result == first.result and len(calls) == 2


def test_groundingdino_cache_on_off_is_numerically_identical(monkeypatch, tmp_path: Path) -> None:
    from groundingdino_server.wrapper import GroundingDINOWrapper

    image = _image(tmp_path / "image.png", (70, 80, 90))
    expected = [{"bbox": [1, 2, 3, 4], "point": [2, 3], "label": "cup", "score": 0.9}]
    calls = []

    def fake_infer(_image_value, _phrase):
        calls.append(1)
        return expected

    cached_wrapper = GroundingDINOWrapper(root=tmp_path, cache_dir=tmp_path / "cache", cache_size=1)
    monkeypatch.setattr(cached_wrapper, "_infer_uncached", fake_infer)
    first, first_cached = cached_wrapper.infer(image, "cup")
    second, second_cached = cached_wrapper.infer(image, "cup")
    assert first == second == expected
    assert not first_cached and second_cached and len(calls) == 1

    uncached_wrapper = GroundingDINOWrapper(root=tmp_path, cache_dir=tmp_path / "off", cache_size=0)
    monkeypatch.setattr(uncached_wrapper, "_infer_uncached", fake_infer)
    off, off_cached = uncached_wrapper.infer(image, "cup")
    assert off == first and not off_cached


def test_pose_ram_and_disk_cache(monkeypatch, tmp_path: Path) -> None:
    import pose_server.wrapper as pose_module

    checkpoint = tmp_path / "checkpoint.pt"
    checkpoint.write_bytes(b"checkpoint")
    monkeypatch.setattr(pose_module, "VGGT_CHECKPOINT", checkpoint)
    monkeypatch.setattr(pose_module, "DA3_MODEL_DIR", checkpoint)
    monkeypatch.setattr(pose_module, "ORIENT_CHECKPOINT", checkpoint)
    images = [_image(tmp_path / "a.png", (1, 2, 3)), _image(tmp_path / "b.png", (4, 5, 6))]
    expected = [{"from_image": 1, "to_image": 2, "translation_direction": "left", "rotation_direction": "none"}]
    calls = []

    def fake_camera(_images):
        calls.append(1)
        return expected, {"extrinsics": __import__("numpy").zeros((2, 3, 4)), "intrinsics": __import__("numpy").zeros((2, 3, 3))}

    kwargs = {"camera_backend": "vggt", "cache_dir": tmp_path / "pose", "cache_size": 1}
    wrapper = pose_module.PoseWrapper(**kwargs)
    monkeypatch.setattr(wrapper, "_camera", fake_camera)
    first = wrapper.infer(images, "camera motion")
    second = wrapper.infer(images, "camera motion")
    assert first[1] == second[1] == expected
    assert not first[2] and second[2] and len(calls) == 1

    wrapper2 = pose_module.PoseWrapper(**kwargs)
    monkeypatch.setattr(wrapper2, "_camera", fake_camera)
    disk = wrapper2.infer(images, "camera motion")
    assert disk[1] == expected and disk[2] and len(calls) == 1
