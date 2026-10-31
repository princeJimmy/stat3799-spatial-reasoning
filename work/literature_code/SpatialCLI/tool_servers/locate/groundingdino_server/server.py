from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .schemas import ConfigResponse, LocateRequest, LocateResponse, LocateResult
from .wrapper import DEFAULT_CACHE_DIR, DEFAULT_MODEL_DIR, DEFAULT_REPO, GroundingDINOWrapper, elapsed_ms


WRAPPER: GroundingDINOWrapper | None = None


def get_wrapper() -> GroundingDINOWrapper:
    global WRAPPER
    if WRAPPER is None:
        WRAPPER = GroundingDINOWrapper(
            repo=os.environ.get("GROUNDINGDINO_REPO", str(DEFAULT_REPO)),
            model_dir=os.environ.get("GROUNDINGDINO_MODEL_DIR", str(DEFAULT_MODEL_DIR)),
            box_threshold=float(os.environ.get("BOX_THRESHOLD", "0.30")),
            text_threshold=float(os.environ.get("TEXT_THRESHOLD", "0.25")),
            nms_iou_threshold=float(os.environ.get("NMS_IOU_THRESHOLD", "0.50")),
            cache_dir=os.environ.get("DISK_CACHE_DIR", str(DEFAULT_CACHE_DIR)),
            cache_size=int(os.environ.get("CACHE_SIZE", "128")),
        )
    return WRAPPER


@asynccontextmanager
async def lifespan(_app: FastAPI):
    wrapper = get_wrapper()
    if os.environ.get("EAGER_LOAD", "1") == "1":
        wrapper.load()
    yield


app = FastAPI(title="SpatialCLI GroundingDINO Server", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, object]:
    wrapper = get_wrapper()
    return {"ok": True, "loaded": wrapper.loaded, "backend": "groundingdino_swinb"}


@app.get("/config", response_model=ConfigResponse)
def config() -> ConfigResponse:
    return ConfigResponse(**get_wrapper().config())


@app.post("/v1/grounding/locate", response_model=LocateResponse)
def locate(req: LocateRequest) -> LocateResponse:
    started = time.perf_counter()
    try:
        items, cached = get_wrapper().infer(req.image, req.phrase)
        return LocateResponse(
            ok=True,
            request_id=req.request_id,
            result=LocateResult(items=items),
            cached=cached,
            latency_ms=elapsed_ms(started),
        )
    except Exception as exc:
        return LocateResponse(
            ok=False,
            request_id=req.request_id,
            error=f"{type(exc).__name__}: {exc}",
            latency_ms=elapsed_ms(started),
        )
