from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .schemas import ConfigResponse, MetricPointItem, MetricPointsRequest, MetricPointsResponse
from .wrapper import DEFAULT_CACHE_DIR, DEFAULT_MODEL_DIR, NestedMetricDepthWrapper, now_ms


WRAPPER: NestedMetricDepthWrapper | None = None


def get_wrapper() -> NestedMetricDepthWrapper:
    global WRAPPER
    if WRAPPER is None:
        WRAPPER = NestedMetricDepthWrapper(
            model_dir=os.environ.get("MODEL_DIR", str(DEFAULT_MODEL_DIR)),
            device=os.environ.get("DEVICE", "cuda"),
            process_res=int(os.environ.get("PROCESS_RES", "504")),
            cache_size=int(os.environ.get("CACHE_SIZE", "8")),
            disk_cache_dir=os.environ.get("DISK_CACHE_DIR", str(DEFAULT_CACHE_DIR)),
        )
    return WRAPPER


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.environ.get("NO_EAGER_LOAD", "0") != "1":
        get_wrapper()
    yield


app = FastAPI(title="SpatialCLI MetricDepth Server", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, object]:
    return {"ok": True, "loaded": WRAPPER is not None, "model": WRAPPER.model_dir.name if WRAPPER else None}


@app.get("/config", response_model=ConfigResponse)
def config() -> ConfigResponse:
    return ConfigResponse(**get_wrapper().config())


@app.post("/v1/depth/metric-points", response_model=MetricPointsResponse)
def metric_points(req: MetricPointsRequest) -> MetricPointsResponse:
    started = time.perf_counter()
    wrapper = get_wrapper()
    try:
        result = wrapper.infer(req.image_path, req.image_base64, req.image_data_url)
        items = []
        for index, point in enumerate(req.effective_points(), 1):
            if req.coord_type == "pixel":
                point_pixel = [float(point[0]), float(point[1])]
                point_norm = wrapper.pixel_to_norm(point_pixel, result.image_size)
            else:
                point_norm = [float(point[0]), float(point[1])]
                point_pixel = wrapper.norm_to_pixel(point_norm, result.image_size)
            sample = wrapper.sample_point(result, point_norm, req.window_size, req.reduction)
            items.append(
                MetricPointItem(
                    label=f"point_{index}",
                    point_norm=point_norm,
                    point_pixel=point_pixel,
                    **sample,
                )
            )
        return MetricPointsResponse(
            request_id=req.request_id,
            ok=True,
            model=wrapper.model_dir.name,
            image_size=list(result.image_size),
            depth_shape=list(result.depth.shape),
            predicted_intrinsics=result.intrinsics.tolist(),
            scale_factor=result.scale_factor,
            points=items,
            window_size=req.window_size,
            reduction=req.reduction,
            latency_ms=now_ms(started),
            cached=result.cached,
        )
    except Exception as exc:
        return MetricPointsResponse(
            request_id=req.request_id,
            ok=False,
            error=f"{type(exc).__name__}: {exc}",
            model=wrapper.model_dir.name,
            image_size=[0, 0],
            depth_shape=[0, 0],
            window_size=req.window_size,
            reduction=req.reduction,
            latency_ms=now_ms(started),
        )
