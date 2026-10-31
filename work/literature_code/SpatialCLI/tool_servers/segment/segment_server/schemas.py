from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SegmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_path: str | None = None
    image_base64: str | None = None
    image_data_url: str | None = None
    query: str = Field(min_length=1)
    request_id: str | None = None

    @model_validator(mode="after")
    def validate_image(self) -> "SegmentRequest":
        if sum(bool(x) for x in (self.image_path, self.image_base64, self.image_data_url)) != 1:
            raise ValueError("Provide exactly one image source.")
        self.query = self.query.strip()
        if not self.query:
            raise ValueError("query must not be blank.")
        return self


class SegmentInstance(BaseModel):
    bbox_2d: list[int]
    polygon_2d: list[list[list[int]]]
    score: float
    area_pixels: int
    polygon_iou: float
    contour_vertices: int
    polygon_vertices: int


class SegmentResponse(BaseModel):
    request_id: str | None = None
    ok: bool
    error: str | None = None
    query: str
    image_size: list[int]
    result: list[SegmentInstance] = Field(default_factory=list)
    latency_ms: float
    cached: bool = False


class ConfigResponse(BaseModel):
    checkpoint: str
    device: str
    confidence_threshold: float
    max_vertices: int
    min_component_area: int
    polygon_iou_threshold: float
    image_cache_size: int
    result_cache_size: int
    disk_cache_dir: str
