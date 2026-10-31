from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Response, status

from .locate_wrapper import DEFAULT_CACHE_DIR, DEFAULT_LOCATE_ROOT, DEFAULT_MODEL_PATH, LocateAnythingRuntime, RuntimeConfig
from .metrics import MetricsStore
from .schemas import BatchLocateRequest, BatchLocateResponse, ErrorInfo, HealthResponse, LocateRequest, LocateResponse, RequestInfo, TimingInfo


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Serve LocateAnything as a reusable grounding tool.")
    parser.add_argument("--locate-root", default=os.environ.get("LOCATEANYTHING_ROOT", str(DEFAULT_LOCATE_ROOT)))
    parser.add_argument("--model", default=None)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=9018)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--dtype", default="bfloat16")
    parser.add_argument("--max-concurrency", type=int, default=1)
    parser.add_argument("--max-queue-size", type=int, default=256)
    parser.add_argument("--cache-size", type=int, default=int(os.environ.get("CACHE_SIZE", "128")))
    parser.add_argument("--disk-cache-dir", default=os.environ.get("DISK_CACHE_DIR", str(DEFAULT_CACHE_DIR)))
    parser.add_argument("--default-mode", default="slow", choices=["slow", "hybrid", "fast"])
    parser.add_argument("--default-prompt-type", default="box", choices=["box", "box_multi", "box_v2", "point", "raw"])
    parser.add_argument("--allow-request-mode", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--allow-request-prompt-type", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--allow-raw-prompt", action="store_true")
    parser.add_argument("--log-jsonl", default="logs/grounding_server.jsonl")
    parser.add_argument("--no-eager-load", action="store_true")
    return parser.parse_args()


def create_app(args: argparse.Namespace) -> FastAPI:
    locate_root = Path(args.locate_root).expanduser().resolve()
    model = Path(args.model).expanduser().resolve() if args.model else DEFAULT_MODEL_PATH
    runtime = LocateAnythingRuntime(
        RuntimeConfig(
            locate_root=locate_root,
            model=model,
            device=args.device,
            dtype=args.dtype,
            cache_dir=Path(args.disk_cache_dir).expanduser().resolve(),
            cache_size=args.cache_size,
        )
    )
    semaphore = asyncio.Semaphore(args.max_concurrency)
    executor = ThreadPoolExecutor(max_workers=args.max_concurrency)
    metrics = MetricsStore()
    log_path = Path(args.log_jsonl)
    if not log_path.is_absolute():
        log_path = Path.cwd() / log_path
    log_path.parent.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="SpatialCLI LocateAnything Server")
    app.state.runtime = runtime
    app.state.metrics = metrics
    app.state.args = args

    def log_row(row: dict[str, Any]) -> None:
        safe = {k: v for k, v in row.items() if k != "image"}
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(safe, ensure_ascii=False) + "\n")

    def align_request(req: LocateRequest) -> LocateResponse | None:
        requested_mode = req.mode
        requested_prompt_type = req.prompt_type
        requested_prompt = req.prompt
        overrides: dict[str, Any] = {}

        if args.allow_request_mode:
            req.mode = req.mode or args.default_mode
        else:
            req.mode = args.default_mode
            if requested_mode and requested_mode != req.mode:
                overrides["requested_mode"] = requested_mode

        if args.allow_request_prompt_type:
            req.prompt_type = req.prompt_type or args.default_prompt_type
        else:
            req.prompt_type = args.default_prompt_type
            if requested_prompt_type and requested_prompt_type != req.prompt_type:
                overrides["requested_prompt_type"] = requested_prompt_type

        if requested_prompt and not args.allow_raw_prompt:
            if not req.phrase:
                response = LocateResponse(
                    ok=False,
                    request=RequestInfo(
                        id=req.request_id,
                        phrase=req.phrase,
                        mode=req.mode,
                        prompt_type=req.prompt_type,
                        metadata={**req.metadata, "server_overrides": {"raw_prompt_disabled": True}},
                    ),
                    error=ErrorInfo(type="bad_request", message="Raw prompt override is disabled; send phrase instead."),
                    timing=TimingInfo(queue_ms=0.0),
                )
                metrics.record_error("bad_request", queue_ms=0.0)
                log_row(response.model_dump())
                return response
            req.prompt = None
            overrides["raw_prompt_ignored"] = True

        if overrides:
            req.metadata = {**req.metadata, "server_overrides": overrides}
        return None

    async def run_locate(req: LocateRequest) -> LocateResponse:
        early_error = align_request(req)
        if early_error is not None:
            return early_error
        queued_start = time.perf_counter()
        if metrics.queued >= args.max_queue_size:
            response = LocateResponse(
                ok=False,
                request=RequestInfo(id=req.request_id, phrase=req.phrase, mode=req.mode, prompt_type=req.prompt_type),
                error=ErrorInfo(type="queue_full", message=f"Queue is full: max_queue_size={args.max_queue_size}"),
                timing=TimingInfo(queue_ms=0.0),
            )
            metrics.record_error("queue_full", queue_ms=0.0)
            log_row(response.model_dump())
            return response

        metrics.queued += 1
        try:
            try:
                if req.queue_timeout_s is None:
                    await semaphore.acquire()
                else:
                    await asyncio.wait_for(semaphore.acquire(), timeout=req.queue_timeout_s)
            except asyncio.TimeoutError:
                queue_ms = (time.perf_counter() - queued_start) * 1000.0
                response = LocateResponse(
                    ok=False,
                    request=RequestInfo(id=req.request_id, phrase=req.phrase, mode=req.mode, prompt_type=req.prompt_type),
                    error=ErrorInfo(type="queue_timeout", message=f"Waited {queue_ms:.1f} ms for worker slot."),
                    timing=TimingInfo(queue_ms=queue_ms),
                )
                metrics.record_error("queue_timeout", queue_ms=queue_ms)
                log_row(response.model_dump())
                return response
        finally:
            metrics.queued -= 1

        queue_ms = (time.perf_counter() - queued_start) * 1000.0
        metrics.inflight += 1
        try:
            loop = asyncio.get_running_loop()
            response = await loop.run_in_executor(executor, runtime.locate, req, queue_ms)
            if response.ok:
                metrics.record_success(
                    response.timing.latency_ms if response.timing else None,
                    response.timing.model_ms if response.timing else None,
                    response.timing.queue_ms if response.timing else None,
                )
            else:
                metrics.record_error(
                    response.error.type if response.error else "unknown",
                    response.timing.latency_ms if response.timing else None,
                    response.timing.queue_ms if response.timing else None,
                )
            log_row(response.model_dump())
            return response
        finally:
            metrics.inflight -= 1
            semaphore.release()

    @app.on_event("startup")
    def startup() -> None:
        if not args.no_eager_load:
            runtime.load()

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            ok=True,
            pid=os.getpid(),
            model=str(model),
            device=args.device,
            dtype=args.dtype,
            loaded=runtime.loaded,
            default_mode=args.default_mode,
            default_prompt_type=args.default_prompt_type,
        )

    @app.get("/metrics")
    def get_metrics() -> dict[str, Any]:
        return metrics.snapshot()

    @app.get("/config")
    def get_config() -> dict[str, Any]:
        return {
            "locate_root": str(locate_root),
            "model": str(model),
            "device": args.device,
            "dtype": args.dtype,
            "max_concurrency": args.max_concurrency,
            "max_queue_size": args.max_queue_size,
            "default_mode": args.default_mode,
            "default_prompt_type": args.default_prompt_type,
            "allow_request_mode": args.allow_request_mode,
            "allow_request_prompt_type": args.allow_request_prompt_type,
            "allow_raw_prompt": args.allow_raw_prompt,
            "log_jsonl": str(log_path),
            "generation_defaults": {
                "max_new_tokens": LocateRequest.model_fields["max_new_tokens"].default,
                "n_future_tokens": LocateRequest.model_fields["n_future_tokens"].default,
                "temperature": LocateRequest.model_fields["temperature"].default,
                "do_sample": LocateRequest.model_fields["do_sample"].default,
                "top_p": LocateRequest.model_fields["top_p"].default,
                "repetition_penalty": LocateRequest.model_fields["repetition_penalty"].default,
            },
            "coordinate_system": "[0,1000] normalized coordinates",
            **runtime.config_summary(),
        }

    @app.post("/v1/grounding/locate", response_model=LocateResponse, response_model_exclude_none=True)
    async def locate(req: LocateRequest, response: Response) -> LocateResponse:
        out = await run_locate(req)
        if not out.ok:
            if out.error and out.error.type in {"queue_full", "queue_timeout"}:
                response.status_code = status.HTTP_429_TOO_MANY_REQUESTS
            elif out.error and out.error.type in {"bad_request", "bad_image", "image_not_found"}:
                response.status_code = status.HTTP_400_BAD_REQUEST
            elif out.error and out.error.type in {"no_bbox", "no_point", "parse_mismatch"}:
                response.status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
            else:
                response.status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        return out

    @app.post("/v1/grounding/batch_locate", response_model=BatchLocateResponse, response_model_exclude_none=True)
    async def batch_locate(req: BatchLocateRequest) -> BatchLocateResponse:
        started = time.perf_counter()
        results: list[LocateResponse] = []
        for item in req.items:
            out = await run_locate(item)
            results.append(out)
            if not out.ok and not req.continue_on_error:
                break
        errors = sum(1 for row in results if not row.ok)
        return BatchLocateResponse(
            ok=errors == 0,
            request_id=req.request_id,
            results=results,
            count=len(results),
            errors=errors,
            latency_ms=(time.perf_counter() - started) * 1000.0,
        )

    return app


def main() -> None:
    args = parse_args()
    uvicorn.run(create_app(args), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
