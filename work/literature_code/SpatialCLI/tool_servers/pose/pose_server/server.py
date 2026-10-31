from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .schemas import ConfigResponse, PoseRequest, PoseResponse
from .wrapper import DEFAULT_CACHE_DIR, PoseWrapper, now_ms


WRAPPER: PoseWrapper | None = None


def get_wrapper() -> PoseWrapper:
    global WRAPPER
    if WRAPPER is None:
        WRAPPER = PoseWrapper(
            camera_backend=os.environ.get("CAMERA_BACKEND", "da3"),
            use_ray_pose=os.environ.get("USE_RAY_POSE", "1") == "1",
            process_res=int(os.environ.get("PROCESS_RES", "504")),
            locate_url=os.environ.get("LOCATE_URL", "http://127.0.0.1:9018/v1/grounding/locate"),
            cache_dir=os.environ.get("DISK_CACHE_DIR", str(DEFAULT_CACHE_DIR)),
            cache_size=int(os.environ.get("CACHE_SIZE", "128")),
        )
    return WRAPPER


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_wrapper()
    yield


app = FastAPI(title="SpatialCLI Pose Server", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, object]:
    wrapper = get_wrapper()
    return {"ok": True, "loaded": wrapper.loaded}


@app.get("/config", response_model=ConfigResponse)
def config() -> ConfigResponse:
    return ConfigResponse(**get_wrapper().config())


@app.post("/v1/pose", response_model=PoseResponse)
def pose(req: PoseRequest) -> PoseResponse:
    started = time.perf_counter()
    kind = "camera" if req.query.strip().lower() in {"camera", "camera pose", "camera motion", "viewpoint motion"} else "object"
    try:
        kind, result, cached, backend = get_wrapper().infer(req.images, req.query)
        return PoseResponse(
            request_id=req.request_id,
            ok=True,
            kind=kind,
            result=result,
            latency_ms=now_ms(started),
            cached=cached,
            backend=backend,
        )
    except Exception as exc:
        return PoseResponse(
            request_id=req.request_id,
            ok=False,
            error=f"{type(exc).__name__}: {exc}",
            kind=kind,
            result=[],
            latency_ms=now_ms(started),
        )
