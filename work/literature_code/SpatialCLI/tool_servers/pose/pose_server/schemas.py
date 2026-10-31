from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PoseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    images: list[str] = Field(min_length=1)
    query: str = Field(min_length=1)
    request_id: str | None = None

    @model_validator(mode="after")
    def normalize(self) -> "PoseRequest":
        self.query = self.query.strip()
        if not self.query:
            raise ValueError("query must not be blank.")
        return self


class PoseResponse(BaseModel):
    request_id: str | None = None
    ok: bool
    error: str | None = None
    kind: str
    result: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: float
    cached: bool = False
    backend: str | None = None


class ConfigResponse(BaseModel):
    camera_backend: str
    use_ray_pose: bool
    process_res: int
    locate_url: str
    cache_dir: str
    cache_size: int
    model_fingerprints: dict[str, str]
    vggt_checkpoint: str
    da3_model_dir: str
    orient_checkpoint: str
