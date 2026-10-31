from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class MetricPointsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_path: str | None = None
    image_base64: str | None = None
    image_data_url: str | None = None
    points_norm: list[list[float]] | None = Field(default=None, min_length=1)
    points_pixel: list[list[float]] | None = Field(default=None, min_length=1)
    coord_type: Literal["norm", "pixel"] = "norm"
    window_size: int = Field(default=1, ge=1, le=101)
    reduction: Literal["center", "mean", "median"] = "center"
    request_id: str | None = None

    @model_validator(mode="after")
    def validate_request(self) -> "MetricPointsRequest":
        if sum(bool(x) for x in (self.image_path, self.image_base64, self.image_data_url)) != 1:
            raise ValueError("Provide exactly one image source.")
        if self.coord_type == "norm" and self.points_norm is None:
            raise ValueError("points_norm is required when coord_type='norm'.")
        if self.coord_type == "pixel" and self.points_pixel is None:
            raise ValueError("points_pixel is required when coord_type='pixel'.")
        if self.window_size % 2 == 0:
            raise ValueError("window_size must be odd.")
        if any(len(point) != 2 for point in self.effective_points()):
            raise ValueError("Each point must contain [x, y].")
        return self

    def effective_points(self) -> list[list[float]]:
        return self.points_pixel or [] if self.coord_type == "pixel" else self.points_norm or []


class MetricPointItem(BaseModel):
    label: str
    point_norm: list[float]
    point_pixel: list[float]
    point_depth_map: list[int]
    depth_m: float
    range_m: float
    confidence: float | None = None


class MetricPointsResponse(BaseModel):
    request_id: str | None = None
    ok: bool
    error: str | None = None
    model: str
    is_metric: bool = True
    estimated: bool = True
    image_size: list[int]
    depth_shape: list[int]
    predicted_intrinsics: list[list[float]] | None = None
    scale_factor: float | None = None
    points: list[MetricPointItem] = Field(default_factory=list)
    window_size: int
    reduction: str
    latency_ms: float
    cached: bool = False


class ConfigResponse(BaseModel):
    repo_root: str
    official_repo: str
    model_dir: str
    device: str
    process_res: int
    cache_size: int
    disk_cache_dir: str
    deterministic_metric_alignment: bool
    coordinate_system: str = "point_norm uses normalized 0-999 coordinates"
    depth_m: str = "Estimated camera-axis Z depth in meters"
    range_m: str = "Estimated Euclidean distance from predicted camera center in meters"
