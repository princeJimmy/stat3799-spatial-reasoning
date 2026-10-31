from __future__ import annotations

import statistics
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any


def summarize(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0, "avg": None, "p50": None, "p90": None, "p99": None}
    vals = sorted(float(v) for v in values)
    return {
        "count": len(vals),
        "avg": statistics.mean(vals),
        "p50": percentile(vals, 0.50),
        "p90": percentile(vals, 0.90),
        "p99": percentile(vals, 0.99),
    }


def percentile(vals: list[float], q: float) -> float:
    if len(vals) == 1:
        return vals[0]
    idx = min(len(vals) - 1, max(0, round((len(vals) - 1) * q)))
    return vals[idx]


@dataclass
class MetricsStore:
    started: float = field(default_factory=time.time)
    requests: int = 0
    successes: int = 0
    errors: int = 0
    queued: int = 0
    inflight: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    model_ms: list[float] = field(default_factory=list)
    queue_ms: list[float] = field(default_factory=list)
    error_types: Counter[str] = field(default_factory=Counter)

    def record_success(self, latency_ms: float | None, model_ms: float | None, queue_ms: float | None) -> None:
        self.requests += 1
        self.successes += 1
        if latency_ms is not None:
            self.latencies_ms.append(float(latency_ms))
        if model_ms is not None:
            self.model_ms.append(float(model_ms))
        if queue_ms is not None:
            self.queue_ms.append(float(queue_ms))

    def record_error(self, error_type: str, latency_ms: float | None = None, queue_ms: float | None = None) -> None:
        self.requests += 1
        self.errors += 1
        self.error_types[error_type] += 1
        if latency_ms is not None:
            self.latencies_ms.append(float(latency_ms))
        if queue_ms is not None:
            self.queue_ms.append(float(queue_ms))

    def snapshot(self) -> dict[str, Any]:
        uptime = max(1e-9, time.time() - self.started)
        return {
            "uptime_s": uptime,
            "requests": self.requests,
            "successes": self.successes,
            "errors": self.errors,
            "queued": self.queued,
            "inflight": self.inflight,
            "qps": self.requests / uptime,
            "latency_ms": summarize(self.latencies_ms),
            "model_ms": summarize(self.model_ms),
            "queue_ms": summarize(self.queue_ms),
            "error_types": dict(self.error_types),
        }

