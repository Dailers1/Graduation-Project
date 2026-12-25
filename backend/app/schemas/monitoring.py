"""Pydantic request and response schemas for the monitoring API."""

from __future__ import annotations

from typing import List, Literal, Optional, Tuple

from pydantic import BaseModel, Field


class CountingLineSchema(BaseModel):
    id: str = "line-1"
    name: str = "主干道计数线"
    p1: Tuple[float, float] = (0.50, 0.25)
    p2: Tuple[float, float] = (0.50, 0.75)


class RoiZoneSchema(BaseModel):
    id: str = "roi-1"
    name: str = "核心监测区"
    polygon: List[Tuple[float, float]] = Field(
        default_factory=lambda: [(0.22, 0.28), (0.78, 0.28), (0.78, 0.72), (0.22, 0.72)]
    )
    congestion_threshold: int = Field(default=10, ge=1, le=200)


class PipelineConfigSchema(BaseModel):
    detector_mode: Literal["mock", "remote_api", "onnx"] = "mock"
    remote_api_url: str = ""
    remote_api_key: str = ""
    onnx_model_path: str = ""
    conf_thresh: float = Field(default=0.25, ge=0.05, le=0.95)
    track_thresh: float = Field(default=0.50, ge=0.10, le=0.95)
    enable_gmc: bool = True
    view_mode: Literal["fused", "rgb", "ir", "split"] = "fused"
    show_trails: bool = True
    night_mode: bool = False
    lines: List[CountingLineSchema] = Field(default_factory=lambda: [CountingLineSchema()])
    rois: List[RoiZoneSchema] = Field(default_factory=lambda: [RoiZoneSchema()])


class CreateSessionRequest(BaseModel):
    name: str = "无人机多模态车流监测任务"
    source_type: Literal["mock_day", "mock_night"] = "mock_day"
    config: Optional[PipelineConfigSchema] = None


class TestRemoteApiRequest(BaseModel):
    api_url: str
    api_key: str = ""
