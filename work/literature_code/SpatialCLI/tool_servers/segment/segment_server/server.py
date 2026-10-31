from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .schemas import ConfigResponse, SegmentRequest, SegmentResponse
from .wrapper import DEFAULT_CACHE_DIR, DEFAULT_CHECKPOINT, Sam3SegmentWrapper, now_ms


WRAPPER: Sam3SegmentWrapper | None = None


def get_wrapper() -> Sam3SegmentWrapper:
    global WRAPPER
    if WRAPPER is None:
        WRAPPER = Sam3SegmentWrapper(
            checkpoint=os.environ.get("CHECKPOINT", str(DEFAULT_CHECKPOINT)),
            device=os.environ.get("DEVICE", "cuda"),
            confidence_threshold=float(os.environ.get("CONFIDENCE_THRESHOLD", "0.3")),
            max_vertices=int(os.environ.get("MAX_VERTICES", "16")),
            min_component_area=int(os.environ.get("MIN_COMPONENT_AREA", "16")),
            polygon_iou_threshold=float(os.environ.get("POLYGON_IOU_THRESHOLD", "0.97")),
            image_cache_size=int(os.environ.get("IMAGE_CACHE_SIZE", "2")),
            result_cache_size=int(os.environ.get("RESULT_CACHE_SIZE", "128")),
            disk_cache_dir=os.environ.get("DISK_CACHE_DIR", str(DEFAULT_CACHE_DIR)),
        )
    return WRAPPER


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.environ.get("NO_EAGER_LOAD", "0") != "1":
        get_wrapper()
    yield


app = FastAPI(title="SpatialCLI Segment Server", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, object]:
    return {"ok": True, "loaded": WRAPPER is not None}


@app.get("/config", response_model=ConfigResponse)
def config() -> ConfigResponse:
    return ConfigResponse(**get_wrapper().config())


@app.post("/v1/segment", response_model=SegmentResponse)
def segment(req: SegmentRequest) -> SegmentResponse:
    started = time.perf_counter()
    try:
        result = get_wrapper().infer(
            image_path=req.image_path,
            image_base64=req.image_base64,
            image_data_url=req.image_data_url,
            query=req.query,
        )
        return SegmentResponse(
            request_id=req.request_id,
            ok=True,
            query=req.query,
            image_size=list(result.image_size),
            result=result.result,
            latency_ms=now_ms(started),
            cached=result.cached,
        )
    except Exception as exc:
        return SegmentResponse(
            request_id=req.request_id,
            ok=False,
            error=f"{type(exc).__name__}: {exc}",
            query=req.query,
            image_size=[0, 0],
            result=[],
            latency_ms=now_ms(started),
        )
