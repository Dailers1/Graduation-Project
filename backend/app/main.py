"""FastAPI entry point for the UAV Multi-Modal Tiny Vehicle Flow Monitoring Platform."""

from __future__ import annotations

import asyncio
import csv
import io
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from app.core.session_manager import SessionManager
from app.db.database import Database
from app.schemas.monitoring import (
    CreateSessionRequest,
    PipelineConfigSchema,
    TestRemoteApiRequest,
)

UPLOAD_DIR = Path(__file__).resolve().parents[1] / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def create_app(db_path: Optional[Path] = None) -> FastAPI:
    app = FastAPI(
        title="无人机多模态微小车辆流监测系统 API",
        description="支持远程 GPU 推理 API / 本地 ONNX / Mock 演示流，内置 ByteTrack(+GMC) 跟踪、双向越线计数与 ROI 拥堵告警。",
        version="1.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    db = Database(db_path=db_path)
    manager = SessionManager(db=db)
    app.state.db = db
    app.state.manager = manager

    @app.get("/api/health")
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "active_sessions": len(manager.sessions),
        }

    @app.post("/api/sessions")
    def create_session(req: CreateSessionRequest) -> Dict[str, Any]:
        session = manager.create_mock_session(
            name=req.name,
            source_type=req.source_type,
            config=req.config,
        )
        return {
            "session_id": session.session_id,
            "name": session.name,
            "source_type": session.source_type,
            "config": session.config.model_dump(),
        }

    @app.post("/api/sessions/upload")
    async def upload_video_session(
        name: str = Form(default="双模态视频监测任务"),
        detector_mode: str = Form(default="remote_api"),
        remote_api_url: str = Form(default=""),
        rgb_video: UploadFile = File(...),
        ir_video: Optional[UploadFile] = File(default=None),
    ) -> Dict[str, Any]:
        uid = uuid.uuid4().hex[:8]
        rgb_ext = Path(rgb_video.filename or "rgb.mp4").suffix or ".mp4"
        rgb_path = UPLOAD_DIR / f"{uid}_rgb{rgb_ext}"
        rgb_path.write_bytes(await rgb_video.read())

        ir_path: Optional[Path] = None
        if ir_video is not None and ir_video.filename:
            ir_ext = Path(ir_video.filename).suffix or ".mp4"
            ir_path = UPLOAD_DIR / f"{uid}_ir{ir_ext}"
            ir_path.write_bytes(await ir_video.read())

        cfg = PipelineConfigSchema(
            detector_mode=detector_mode if detector_mode in ("mock", "remote_api", "onnx") else "remote_api",
            remote_api_url=remote_api_url,
        )
        session = manager.create_video_session(
            name=name,
            rgb_video_path=rgb_path,
            ir_video_path=ir_path,
            config=cfg,
        )
        return {
            "session_id": session.session_id,
            "name": session.name,
            "source_type": session.source_type,
            "has_ir": ir_path is not None,
            "config": session.config.model_dump(),
        }

    @app.get("/api/sessions")
    def list_sessions(limit: int = 50) -> List[Dict[str, Any]]:
        return db.list_sessions(limit=limit)

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str) -> Dict[str, Any]:
        record = db.get_session(session_id)
        if not record:
            raise HTTPException(status_code=404, detail="监测任务不存在")
        record["is_active"] = session_id in manager.sessions
        return record

    @app.put("/api/sessions/{session_id}/config")
    def update_session_config(session_id: str, cfg: PipelineConfigSchema) -> Dict[str, Any]:
        session = manager.update_config(session_id, cfg)
        if not session:
            raise HTTPException(status_code=404, detail="当前活跃任务不存在")
        return {
            "session_id": session_id,
            "config": session.config.model_dump(),
        }

    @app.post("/api/sessions/{session_id}/stop")
    def stop_session(session_id: str) -> Dict[str, Any]:
        record = manager.stop_session(session_id)
        if not record:
            raise HTTPException(status_code=404, detail="监测任务不存在")
        return record

    @app.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str) -> Dict[str, Any]:
        manager.stop_session(session_id)
        deleted = db.delete_session(session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="监测任务不存在")
        return {"deleted": True, "session_id": session_id}

    @app.get("/api/sessions/{session_id}/export")
    def export_session_csv(session_id: str) -> StreamingResponse:
        # Flush latest live stats if session is still running
        active = manager.get(session_id)
        if active is not None and active.last_stats:
            db.update_session_stats(session_id, active.last_stats)

        record = db.get_session(session_id)
        if not record:
            raise HTTPException(status_code=404, detail="监测任务不存在")

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["指标项", "数值"])
        writer.writerow(["任务ID", record["id"]])
        writer.writerow(["任务名称", record["name"]])
        writer.writerow(["数据源类型", record["source_type"]])
        writer.writerow(["推理模式", record["detector_mode"]])
        writer.writerow(["开始时间", record["created_at"]])
        writer.writerow(["结束时间", record["ended_at"] or "进行中"])
        writer.writerow(["总处理帧数", record["total_frames"]])
        writer.writerow(["独立车辆总数", record["unique_vehicles"]])
        writer.writerow(["正向越线计数 (IN)", record["total_in"]])
        writer.writerow(["反向越线计数 (OUT)", record["total_out"]])
        writer.writerow(["平均像素车速 (px/frame)", record["avg_speed_px"]])
        writer.writerow([])
        writer.writerow(["车型", "英文类别", "累计数量"])
        for item in record.get("class_counts", []):
            writer.writerow([item.get("label", ""), item.get("key", ""), item.get("count", 0)])

        csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
        headers = {"Content-Disposition": f'attachment; filename="traffic_report_{session_id}.csv"'}
        return StreamingResponse(io.BytesIO(csv_bytes), media_type="text/csv; charset=utf-8", headers=headers)

    @app.post("/api/detector/test-remote")
    async def test_remote_api(req: TestRemoteApiRequest) -> Dict[str, Any]:
        if not req.api_url.startswith(("http://", "https://")):
            return {"ok": False, "message": "API 地址必须以 http:// 或 https:// 开头"}
        headers = {}
        if req.api_key:
            headers["Authorization"] = f"Bearer {req.api_key}"
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(req.api_url, headers=headers)
            return {
                "ok": resp.status_code < 500,
                "status_code": resp.status_code,
                "message": f"连接成功（HTTP {resp.status_code}）",
            }
        except Exception as exc:
            return {"ok": False, "message": f"连接失败: {exc}"}

    @app.websocket("/ws/stream/{session_id}")
    async def stream_session(websocket: WebSocket, session_id: str) -> None:
        await websocket.accept()
        session = manager.get(session_id)
        if session is None:
            await websocket.send_json({"error": "监测任务不存在或已结束", "closed": True})
            await websocket.close()
            return

        async def _recv_controls() -> None:
            try:
                while True:
                    msg = await websocket.receive_json()
                    action = msg.get("action")
                    if action == "pause":
                        session.paused = True
                    elif action == "resume":
                        session.paused = False
                    elif action == "reset":
                        session.tracker.reset()
                        session.analyzer.reset()
            except WebSocketDisconnect:
                pass
            except Exception:
                pass

        recv_task = asyncio.create_task(_recv_controls())
        frame_counter = 0
        try:
            while not session.stopped:
                if session.paused:
                    await asyncio.sleep(0.1)
                    continue

                payload = await asyncio.to_thread(session.step)
                await websocket.send_json(payload)
                frame_counter += 1
                if frame_counter % 30 == 0:
                    db.update_session_stats(session_id, session.last_stats)
                await asyncio.sleep(0.05)  # ~18-20 FPS smooth local streaming
        except WebSocketDisconnect:
            pass
        finally:
            recv_task.cancel()
            if session.last_stats:
                db.update_session_stats(session_id, session.last_stats)

    return app


app = create_app()
