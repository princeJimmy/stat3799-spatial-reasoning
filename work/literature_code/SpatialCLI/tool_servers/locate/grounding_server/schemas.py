from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


Mode = Literal["slow", "hybrid", "fast"]
PromptType = Literal["box", "box_multi", "box_v2", "point", "raw"]


class LocateRequest(BaseModel):
    image: str = Field(..., description="Image path, data URL, or base64 image bytes.")
    phrase: str | None = Field(None, description="Object or region description.")
    prompt: str | None = Field(None, description="Exact LocateAnything prompt; disabled by default.")
    mode: Mode | None = None
    prompt_type: PromptType | None = None
    max_new_tokens: int = Field(2048, ge=1, le=8192)
    n_future_tokens: int = Field(6, ge=0, le=64)
    temperature: float = Field(0.7, ge=0.0, le=2.0)
    do_sample: bool = True
    top_p: float = Field(0.9, ge=0.0, le=1.0)
    repetition_penalty: float = Field(1.1, ge=0.0, le=10.0)
    request_id: str = Field(default_factory=lambda: uuid4().hex)
    metadata: dict[str, Any] = Field(default_factory=dict)
    queue_timeout_s: float | None = Field(1800.0, ge=0.001)

    @model_validator(mode="after")
    def validate_prompt_or_phrase(self) -> "LocateRequest":
        if not self.prompt and not self.phrase:
            raise ValueError("Either prompt or phrase is required.")
        return self


class BatchLocateRequest(BaseModel):
    items: list[LocateRequest]
    continue_on_error: bool = True
    request_id: str = Field(default_factory=lambda: uuid4().hex)


class ErrorInfo(BaseModel):
    type: str
    message: str


class RequestInfo(BaseModel):
    id: str
    phrase: str | None = None
    prompt: str | None = None
    mode: str | None = None
    prompt_type: str | None = None
    image_size: list[int] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class LocateResult(BaseModel):
    bbox: list[int] | None = None
    point: list[int] | None = None
    bbox_pixel: list[float] | None = None
    point_pixel: list[float] | None = None
    qwen_json: list[dict[str, Any]] | None = None
    items: list[dict[str, Any]] | None = None


class ModelOutput(BaseModel):
    raw_answer: str | None = None


class TimingInfo(BaseModel):
    latency_ms: float | None = None
    queue_ms: float | None = None
    model_ms: float | None = None


class LocateResponse(BaseModel):
    ok: bool
    request: RequestInfo
    result: LocateResult | None = None
    model_output: ModelOutput | None = None
    timing: TimingInfo | None = None
    error: ErrorInfo | None = None
    cached: bool = False


class BatchLocateResponse(BaseModel):
    ok: bool
    request_id: str
    results: list[LocateResponse]
    count: int
    errors: int
    latency_ms: float


class HealthResponse(BaseModel):
    ok: bool
    pid: int
    model: str
    device: str
    dtype: str
    loaded: bool
    default_mode: str
    default_prompt_type: str
