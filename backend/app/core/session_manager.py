"""Session pipeline manager orchestrating video sources, detectors, ByteTrack, and analytics."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

try:
    import cv2  # type: ignore
except Exception:  # pragma: no cover
    cv2 = None

from app.core.analytics import TrafficAnalyzer
from app.core.detector import (
    BaseDualDetector,
    MockDroneTrafficSource,
    OnnxDualDetector,
    RemoteApiDetector,
    encode_rgb_jpeg_b64,
)
from app.core.renderer import render_monitoring_frame
from app.core.tracker import ByteTracker
from app.core.types import CountingLine, Detection, RoiZone
from app.db.database import Database
from app.schemas.monitoring import PipelineConfigSchema


def _to_core_lines(cfg: PipelineConfigSchema) -> List[CountingLine]:
    return [CountingLine(id=l.id, name=l.name, p1=l.p1, p2=l.p2) for l in cfg.lines]


def _to_core_rois(cfg: PipelineConfigSchema) -> List[RoiZone]:
    return [
        RoiZone(
            id=r.id,
            name=r.name,
            polygon=r.polygon,
            congestion_threshold=r.congestion_threshold,
        )
        for r in cfg.rois
    ]


@dataclass
class ActiveSession:
    session_id: str
    name: str
    source_type: str
    config: PipelineConfigSchema
    tracker: ByteTracker
    analyzer: TrafficAnalyzer
    mock_source: Optional[MockDroneTrafficSource] = None
    rgb_video_path: Optional[str] = None
    ir_video_path: Optional[str] = None
    rgb_cap: Optional[Any] = None
    ir_cap: Optional[Any] = None
    detector: Optional[BaseDualDetector] = None
    paused: bool = False
    stopped: bool = False
    last_stats: Dict[str, Any] = field(default_factory=dict)
    last_error: str = ""
    _last_step_ts: float = field(default_factory=time.perf_counter)

    def open_videos(self) -> None:
        if cv2 is None or not hasattr(cv2, "VideoCapture"):
            raise RuntimeError("读取视频文件需要可用的 OpenCV (cv2) 环境")
        if self.rgb_video_path:
            self.rgb_cap = cv2.VideoCapture(self.rgb_video_path)
        if self.ir_video_path:
            self.ir_cap = cv2.VideoCapture(self.ir_video_path)

    def release(self) -> None:
        if self.rgb_cap is not None:
            self.rgb_cap.release()
            self.rgb_cap = None
        if self.ir_cap is not None:
            self.ir_cap.release()
            self.ir_cap = None
        if isinstance(self.detector, RemoteApiDetector):
            self.detector.close()

    def rebuild_detector(self) -> None:
        if isinstance(self.detector, RemoteApiDetector):
            self.detector.close()
        self.detector = None
        self.last_error = ""

        if self.config.detector_mode == "remote_api" and self.config.remote_api_url:
            self.detector = RemoteApiDetector(
                api_url=self.config.remote_api_url,
                api_key=self.config.remote_api_key,
            )
        elif self.config.detector_mode == "onnx" and self.config.onnx_model_path:
            try:
                self.detector = OnnxDualDetector(model_path=self.config.onnx_model_path)
            except Exception as exc:
                self.last_error = f"ONNX 模型加载失败: {exc}"
                self.detector = None

    def _read_next_frames(self) -> Tuple[np.ndarray, Optional[np.ndarray], List[Detection]]:
        if self.mock_source is not None:
            self.mock_source.night_mode = self.config.night_mode
            return self.mock_source.next_frame(conf_thresh=self.config.conf_thresh)

        assert self.rgb_cap is not None
        ok, rgb_bgr = self.rgb_cap.read()
        if not ok:
            # Loop uploaded video seamlessly for continuous demo
            self.rgb_cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, rgb_bgr = self.rgb_cap.read()
            if not ok:
                raise RuntimeError("无法读取上传的视频帧")
        rgb = rgb_bgr[:, :, ::-1].copy()

        ir = None
        if self.ir_cap is not None:
            ok_ir, ir_frame = self.ir_cap.read()
            if not ok_ir:
                self.ir_cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok_ir, ir_frame = self.ir_cap.read()
            if ok_ir:
                ir = ir_frame[:, :, ::-1].copy()
        return rgb, ir, []

    def step(self) -> Dict[str, Any]:
        t0 = time.perf_counter()
        rgb, ir, mock_dets = self._read_next_frames()
        h, w = rgb.shape[:2]

        # Choose detection source
        if self.config.detector_mode == "mock" and self.mock_source is not None:
            detections = mock_dets
            self.last_error = ""
        elif self.detector is not None:
            try:
                detections = self.detector.detect(rgb, ir, conf_thresh=self.config.conf_thresh)
                self.last_error = ""
            except Exception as exc:
                detections = mock_dets if self.mock_source is not None else []
                self.last_error = f"推理接口调用异常（已保持画面运行）: {exc}"
        else:
            detections = mock_dets
            if self.config.detector_mode == "remote_api" and not self.config.remote_api_url:
                self.last_error = "请先在配置中填写远程推理 API 地址"

        # Tracking (ByteTrack + optional GMC)
        self.tracker.track_thresh = self.config.track_thresh
        self.tracker.enable_gmc = self.config.enable_gmc
        tracks = self.tracker.update(detections, frame_bgr=rgb)

        # Analytics
        stats = self.analyzer.update(tracks, frame_width=w, frame_height=h)
        self.last_stats = stats

        # Render annotated frame
        congested_ids = {r["id"] for r in stats["roi_stats"] if r["congested"]}
        line_count_map = {lc["id"]: {"in": lc["in"], "out": lc["out"]} for lc in stats["line_counts"]}
        rendered = render_monitoring_frame(
            rgb_frame=rgb,
            ir_frame=ir,
            tracks=tracks,
            lines=self.analyzer.lines,
            rois=self.analyzer.rois,
            line_counts=line_count_map,
            congested_roi_ids=congested_ids,
            view_mode=self.config.view_mode,
            show_trails=self.config.show_trails,
        )

        frame_b64 = encode_rgb_jpeg_b64(rendered, quality=80)

        now = time.perf_counter()
        dt = max(1e-3, now - self._last_step_ts)
        self._last_step_ts = now
        proc_ms = round((now - t0) * 1000.0, 1)

        return {
            "session_id": self.session_id,
            "frame_b64": frame_b64,
            "width": w,
            "height": h,
            "fps": round(min(60.0, 1.0 / dt), 1),
            "proc_ms": proc_ms,
            "detector_mode": self.config.detector_mode,
            "view_mode": self.config.view_mode,
            "error": self.last_error,
            "stats": stats,
        }


class SessionManager:
    """Registry of active monitoring sessions backed by SQLite persistence."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.sessions: Dict[str, ActiveSession] = {}

    def create_mock_session(
        self,
        name: str,
        source_type: str = "mock_day",
        config: Optional[PipelineConfigSchema] = None,
    ) -> ActiveSession:
        cfg = config or PipelineConfigSchema()
        cfg.night_mode = source_type == "mock_night"
        session_id = uuid.uuid4().hex[:12]

        tracker = ByteTracker(track_thresh=cfg.track_thresh, enable_gmc=cfg.enable_gmc)
        analyzer = TrafficAnalyzer(lines=_to_core_lines(cfg), rois=_to_core_rois(cfg))
        mock_src = MockDroneTrafficSource(night_mode=cfg.night_mode)

        session = ActiveSession(
            session_id=session_id,
            name=name,
            source_type=source_type,
            config=cfg,
            tracker=tracker,
            analyzer=analyzer,
            mock_source=mock_src,
        )
        session.rebuild_detector()
        self.sessions[session_id] = session
        self.db.create_session(
            session_id=session_id,
            name=name,
            source_type=source_type,
            detector_mode=cfg.detector_mode,
            remote_api_url=cfg.remote_api_url,
            config=cfg.model_dump(),
        )
        return session

    def create_video_session(
        self,
        name: str,
        rgb_video_path: Path,
        ir_video_path: Optional[Path] = None,
        config: Optional[PipelineConfigSchema] = None,
    ) -> ActiveSession:
        cfg = config or PipelineConfigSchema()
        session_id = uuid.uuid4().hex[:12]
        tracker = ByteTracker(track_thresh=cfg.track_thresh, enable_gmc=cfg.enable_gmc)
        analyzer = TrafficAnalyzer(lines=_to_core_lines(cfg), rois=_to_core_rois(cfg))

        session = ActiveSession(
            session_id=session_id,
            name=name,
            source_type="upload_video",
            config=cfg,
            tracker=tracker,
            analyzer=analyzer,
            rgb_video_path=str(rgb_video_path),
            ir_video_path=str(ir_video_path) if ir_video_path else None,
        )
        session.open_videos()
        session.rebuild_detector()
        self.sessions[session_id] = session
        self.db.create_session(
            session_id=session_id,
            name=name,
            source_type="upload_video",
            detector_mode=cfg.detector_mode,
            remote_api_url=cfg.remote_api_url,
            config=cfg.model_dump(),
        )
        return session

    def get(self, session_id: str) -> Optional[ActiveSession]:
        return self.sessions.get(session_id)

    def update_config(self, session_id: str, new_cfg: PipelineConfigSchema) -> Optional[ActiveSession]:
        session = self.sessions.get(session_id)
        if not session:
            return None
        need_rebuild = (
            new_cfg.detector_mode != session.config.detector_mode
            or new_cfg.remote_api_url != session.config.remote_api_url
            or new_cfg.remote_api_key != session.config.remote_api_key
            or new_cfg.onnx_model_path != session.config.onnx_model_path
        )
        session.config = new_cfg
        session.analyzer.update_config(_to_core_lines(new_cfg), _to_core_rois(new_cfg))
        if need_rebuild:
            session.rebuild_detector()
        self.db.update_session_stats(
            session_id=session_id,
            stats=session.last_stats,
            detector_mode=new_cfg.detector_mode,
            remote_api_url=new_cfg.remote_api_url,
            config=new_cfg.model_dump(),
        )
        return session

    def stop_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        session = self.sessions.pop(session_id, None)
        if session is not None:
            session.stopped = True
            self.db.update_session_stats(
                session_id=session_id,
                stats=session.last_stats,
                detector_mode=session.config.detector_mode,
                remote_api_url=session.config.remote_api_url,
                config=session.config.model_dump(),
                status="completed",
            )
            session.release()
        return self.db.get_session(session_id)
