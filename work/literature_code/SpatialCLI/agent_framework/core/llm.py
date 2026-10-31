from __future__ import annotations

import os
import time
from typing import Any

import requests


def retry_settings() -> tuple[int, float]:
    try:
        retries = max(0, int(os.getenv("LLM_MAX_RETRIES", "0")))
    except ValueError:
        retries = 0
    try:
        base_delay_s = max(0.0, float(os.getenv("LLM_RETRY_BASE_SECONDS", "2")))
    except ValueError:
        base_delay_s = 2.0
    return retries, base_delay_s


def retry_delay_s(response: requests.Response | None, attempt: int, base_delay_s: float) -> float:
    if response is not None:
        try:
            return max(0.0, float(response.headers.get("Retry-After", "")))
        except ValueError:
            pass
    return base_delay_s * (2**attempt)


def build_generation_params(
    enable_thinking: bool,
    max_tokens: int | None = None,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    if enable_thinking:
        params = {
            "temperature": 1.0,
            "top_p": 0.95,
            "top_k": 20,
            "min_p": 0.0,
            "presence_penalty": 1.5,
            "repetition_penalty": 1.0,
            "max_tokens": max_tokens or 40960,
            "chat_template_kwargs": {"enable_thinking": True},
        }
    else:
        params = {
        "temperature": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "min_p": 0.0,
        "presence_penalty": 1.5,
        "repetition_penalty": 1.0,
        "max_tokens": max_tokens or 32768,
        "chat_template_kwargs": {"enable_thinking": False},
        }
    if reasoning_effort:
        # External OpenAI-compatible gateways accept reasoning_effort directly,
        # but do not share the local vLLM sampler extensions (for example top_k
        # and min_p). Keep only the common thinking token budget.
        params = {
            "max_tokens": params["max_tokens"],
            "reasoning_effort": reasoning_effort,
        }
    return params


def call_chat_completion(
    *,
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    sampling_params: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {"model": model, "messages": messages, **sampling_params}
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
    started = time.perf_counter()
    max_retries, base_delay_s = retry_settings()
    for attempt in range(max_retries + 1):
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
            latency_ms = (time.perf_counter() - started) * 1000.0
            try:
                body = resp.json()
            except Exception:
                body = {"raw_text": resp.text}
            if resp.status_code < 400:
                return response_from_body(body, status_code=resp.status_code, latency_ms=latency_ms)
            if resp.status_code in {429, 500, 502, 503, 504} and attempt < max_retries:
                time.sleep(retry_delay_s(resp, attempt, base_delay_s))
                continue
            return {"ok": False, "status_code": resp.status_code, "latency_ms": latency_ms, "error": body}
        except requests.RequestException as exc:
            if attempt < max_retries:
                time.sleep(retry_delay_s(None, attempt, base_delay_s))
                continue
            return {
                "ok": False,
                "status_code": None,
                "latency_ms": (time.perf_counter() - started) * 1000.0,
                "content": "",
                "reasoning": None,
                "error": {"type": type(exc).__name__, "message": str(exc)},
            }


def response_from_body(body: dict[str, Any], *, status_code: int, latency_ms: float) -> dict[str, Any]:
    choice = (body.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    return {
        "ok": True,
        "status_code": status_code,
        "latency_ms": latency_ms,
        "content": message.get("content") or "",
        "reasoning": message.get("reasoning") or message.get("reasoning_content"),
        "finish_reason": choice.get("finish_reason"),
        "usage": body.get("usage"),
        "raw": body,
    }
