from __future__ import annotations

import argparse
import asyncio
import itertools
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fuse LocateAnything and GroundingDINO detections")
    parser.add_argument(
        "--locate-url",
        action="append",
        dest="locate_urls",
        help="LocateAnything endpoint. Repeat to load-balance several replicas.",
    )
    parser.add_argument("--dino-url", default="http://127.0.0.1:9089/v1/grounding/locate")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=9028)
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("--backlog", type=int, default=16384)
    parser.add_argument("--match-iou", type=float, default=0.50)
    parser.add_argument("--dedup-iou", type=float, default=0.75)
    args = parser.parse_args()
    # Keep the original single-replica invocation fully backward compatible.
    args.locate_urls = args.locate_urls or ["http://127.0.0.1:9018/v1/grounding/locate"]
    return args


def box_iou(left: list[int], right: list[int]) -> float:
    x1 = max(left[0], right[0])
    y1 = max(left[1], right[1])
    x2 = min(left[2], right[2])
    y2 = min(left[3], right[3])
    intersection = max(0, x2 - x1) * max(0, y2 - y1)
    area_left = max(0, left[2] - left[0]) * max(0, left[3] - left[1])
    area_right = max(0, right[2] - right[0]) * max(0, right[3] - right[1])
    return intersection / max(area_left + area_right - intersection, 1)


def box_containment(left: list[int], right: list[int]) -> float:
    """Intersection divided by the smaller area (1 means one box contains the other)."""
    x1 = max(left[0], right[0])
    y1 = max(left[1], right[1])
    x2 = min(left[2], right[2])
    y2 = min(left[3], right[3])
    intersection = max(0, x2 - x1) * max(0, y2 - y1)
    area_left = max(0, left[2] - left[0]) * max(0, left[3] - left[1])
    area_right = max(0, right[2] - right[0]) * max(0, right[3] - right[1])
    return intersection / max(min(area_left, area_right), 1)


def normalize_items(body: dict[str, Any], source: str) -> list[dict[str, Any]]:
    rows = []
    for item in ((body.get("result") or {}).get("items") or []):
        box = item.get("bbox") or item.get("bbox_2d")
        if not isinstance(box, list) or len(box) != 4:
            continue
        coords = [max(0, min(999, int(round(float(value))))) for value in box]
        left, right = sorted((coords[0], coords[2]))
        top, bottom = sorted((coords[1], coords[3]))
        if right <= left or bottom <= top:
            continue
        rows.append(
            {
                "bbox": [left, top, right, bottom],
                "point": [(left + right) // 2, (top + bottom) // 2],
                "label": item.get("label"),
                "score": float(item.get("score", 1.0 if source == "locateanything" else 0.0)),
                "sources": [source],
            }
        )
    return rows


def fuse_items(
    locate_items: list[dict[str, Any]],
    dino_items: list[dict[str, Any]],
    *,
    match_iou: float,
    dedup_iou: float,
) -> list[dict[str, Any]]:
    """Cross-confirm matching boxes, then retain reliable unmatched detections."""

    output: list[dict[str, Any]] = []
    used_dino: set[int] = set()
    for locate in locate_items:
        candidates = [(box_iou(locate["bbox"], item["bbox"]), index) for index, item in enumerate(dino_items)]
        overlap, index = max(candidates, default=(0.0, -1))
        if overlap >= match_iou and index not in used_dino:
            dino = dino_items[index]
            used_dino.add(index)
            # LocateAnything is strong at referring expressions; DINO supplies
            # an independent geometric check. Give the former a stable 2:1
            # coordinate weight instead of exposing backend selection to LLMs.
            fused_box = [int(round((2 * a + b) / 3)) for a, b in zip(locate["bbox"], dino["bbox"])]
            row = {
                "bbox": fused_box,
                "point": [(fused_box[0] + fused_box[2]) // 2, (fused_box[1] + fused_box[3]) // 2],
                "label": locate.get("label") or dino.get("label"),
                "score": max(locate["score"], dino["score"]),
                "sources": ["locateanything", "groundingdino_swinb"],
                "cross_iou": round(overlap, 6),
            }
            output.append(row)
        else:
            output.append(locate)
    output.extend(item for index, item in enumerate(dino_items) if index not in used_dino)

    deduplicated: list[dict[str, Any]] = []
    for item in sorted(output, key=lambda row: (-len(row["sources"]), -row["score"], row["bbox"])):
        if any(
            box_iou(item["bbox"], kept["bbox"]) >= dedup_iou
            or box_containment(item["bbox"], kept["bbox"]) >= 0.90
            for kept in deduplicated
        ):
            continue
        deduplicated.append(item)
    return deduplicated


def create_app(args: argparse.Namespace) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.client = httpx.AsyncClient(timeout=args.timeout)
        app.state.locate_urls = tuple(args.locate_urls)
        # Replica choice is deliberately internal: all callers continue to use
        # the single Fusion endpoint on :9028.
        app.state.locate_cycle = itertools.cycle(app.state.locate_urls)
        yield
        await app.state.client.aclose()

    app = FastAPI(title="SpatialCLI Locate fusion", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        checks = await asyncio.gather(
            *(app.state.client.get(url.rsplit("/v1/", 1)[0] + "/health") for url in app.state.locate_urls),
            app.state.client.get(args.dino_url.rsplit("/v1/", 1)[0] + "/health"),
            return_exceptions=True,
        )
        locate_checks, dino_check = checks[:-1], checks[-1]
        return {
            "ok": any(isinstance(item, httpx.Response) and item.is_success for item in locate_checks)
            or (isinstance(dino_check, httpx.Response) and dino_check.is_success),
            "locate_urls": list(app.state.locate_urls),
            "dino_url": args.dino_url,
            "locate_replicas_healthy": sum(
                isinstance(item, httpx.Response) and item.is_success for item in locate_checks
            ),
        }

    @app.get("/config")
    async def config() -> dict[str, Any]:
        return {
            "locate_urls": list(app.state.locate_urls),
            "dino_url": args.dino_url,
            "match_iou": args.match_iou,
            "dedup_iou": args.dedup_iou,
            "backlog": args.backlog,
        }

    @app.post("/v1/grounding/locate")
    async def locate(request: Request) -> JSONResponse:
        started = time.perf_counter()
        payload = await request.json()
        locate_url = next(app.state.locate_cycle)
        responses = await asyncio.gather(
            app.state.client.post(locate_url, json=payload),
            app.state.client.post(args.dino_url, json=payload),
            return_exceptions=True,
        )
        bodies: list[dict[str, Any]] = []
        for response in responses:
            if isinstance(response, httpx.Response):
                try:
                    bodies.append(response.json())
                except Exception:
                    bodies.append({"ok": False, "error": response.text[:1000]})
            else:
                bodies.append({"ok": False, "error": f"{type(response).__name__}: {response}"})
        locate_body, dino_body = bodies
        locate_items = normalize_items(locate_body, "locateanything") if locate_body.get("ok") else []
        dino_items = normalize_items(dino_body, "groundingdino_swinb") if dino_body.get("ok") else []
        items = fuse_items(
            locate_items,
            dino_items,
            match_iou=args.match_iou,
            dedup_iou=args.dedup_iou,
        )
        body = {
            "ok": bool(locate_body.get("ok") or dino_body.get("ok")),
            "result": {"items": items},
            "backend": "locate_fusion",
            "latency_ms": (time.perf_counter() - started) * 1000.0,
            "source_status": {
                "locateanything": {
                    "ok": bool(locate_body.get("ok")),
                    "endpoint": locate_url,
                },
                "groundingdino_swinb": bool(dino_body.get("ok")),
            },
        }
        if not body["ok"]:
            body["error"] = {"locateanything": locate_body.get("error"), "groundingdino": dino_body.get("error")}
        return JSONResponse(status_code=200 if body["ok"] else 502, content=body)

    return app


def main() -> None:
    args = parse_args()
    uvicorn.run(create_app(args), host=args.host, port=args.port, backlog=args.backlog)


if __name__ == "__main__":
    main()
