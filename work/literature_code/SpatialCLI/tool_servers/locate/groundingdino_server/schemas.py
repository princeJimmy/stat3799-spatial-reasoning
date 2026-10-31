from __future__ import annotations

from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LocateRequest(BaseModel):
    """Compatible subset of the existing LocateAnything request."""

    model_config = ConfigDict(extra="ignore")

    image: str
    phrase: str = Field(min_length=1)
    request_id: str = Field(default_factory=lambda: uuid4().hex)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def normalize(self) -> "LocateRequest":
        self.phrase = self.phrase.strip()
        if not self.phrase:
            raise ValueError("phrase must not be blank")
        return self


class LocateItem(BaseModel):
    bbox: list[int]
    point: list[int]
    label: str
    score: float


class LocateResult(BaseModel):
    items: list[LocateItem] = Field(default_factory=list)


class LocateResponse(BaseModel):
    ok: bool
    request_id: str
    result: LocateResult = Field(default_factory=LocateResult)
    error: str | None = None
    backend: str = "groundingdino_swinb"
    cached: bool = False
    latency_ms: float


class ConfigResponse(BaseModel):
    repo: str
    config: str
    checkpoint: str
    text_encoder: str
    device: str
    box_threshold: float
    text_threshold: float
    nms_iou_threshold: float
    cache_dir: str
    cache_size: int
    model_fingerprint: str
