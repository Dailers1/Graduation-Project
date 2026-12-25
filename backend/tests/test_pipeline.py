"""Automated tests for ByteTrack, TrafficAnalyzer, and FastAPI endpoints."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.analytics import TrafficAnalyzer
from app.core.tracker import ByteTracker
from app.core.types import CountingLine, Detection, RoiZone
from app.main import create_app


def test_bytetrack_id_continuity_and_low_score_recovery() -> None:
    """ByteTrack should preserve track ID even when detection confidence dips temporarily."""
    tracker = ByteTracker(track_thresh=0.5, low_thresh=0.15, enable_gmc=False)
    ids_seen = []

    # Simulate a tiny vehicle moving smoothly from x=100 to x=160
    for step in range(6):
        x1 = 100.0 + step * 10.0
        # Step 3 simulates occlusion where confidence drops below track_thresh (0.32 < 0.5)
        score = 0.32 if step == 3 else 0.88
        dets = [Detection(bbox=(x1, 200.0, x1 + 26.0, 214.0), score=score, class_id=0)]
        tracks = tracker.update(dets)
        assert len(tracks) == 1
        ids_seen.append(tracks[0].track_id)

    assert len(set(ids_seen)) == 1, f"Expected single continuous track ID, got {ids_seen}"


def test_bidirectional_line_crossing_and_roi_congestion() -> None:
    """Verify exact IN/OUT counts without double counting and ROI congestion alert."""
    tracker = ByteTracker(track_thresh=0.5, enable_gmc=False)
    analyzer = TrafficAnalyzer(
        lines=[CountingLine(id="l1", name="中线", p1=(0.5, 0.1), p2=(0.5, 0.9))],
        rois=[
            RoiZone(
                id="r1",
                name="测试区",
                polygon=[(0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8)],
                congestion_threshold=2,
            )
        ],
    )
    w, h = 1000, 500

    # Vehicle A moves left -> right across x=500; Vehicle B moves right -> left across x=500
    last_stats = {}
    for step in range(12):
        ax = 420.0 + step * 16.0
        bx = 580.0 - step * 16.0
        dets = [
            Detection(bbox=(ax - 12, 180, ax + 12, 196), score=0.92, class_id=0),
            Detection(bbox=(bx - 16, 300, bx + 16, 318), score=0.89, class_id=1),
        ]
        tracks = tracker.update(dets)
        last_stats = analyzer.update(tracks, frame_width=w, frame_height=h)

    assert last_stats["total_in"] == 1
    assert last_stats["total_out"] == 1
    assert last_stats["total_crossings"] == 2
    assert last_stats["unique_vehicles"] == 2
    assert len(last_stats["alerts"]) >= 1
    assert last_stats["roi_stats"][0]["congested"] is True


def test_fastapi_session_lifecycle_and_websocket(tmp_path: Path) -> None:
    """End-to-end test of REST API, live config update, WebSocket stream, and CSV export."""
    app = create_app(db_path=tmp_path / "test.db")
    client = TestClient(app)

    # 1. Health check
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    # 2. Create mock session
    r = client.post(
        "/api/sessions",
        json={"name": "单元测试任务", "source_type": "mock_day"},
    )
    assert r.status_code == 200
    session_id = r.json()["session_id"]

    # 3. Stream a few frames via WebSocket
    with client.websocket_connect(f"/ws/stream/{session_id}") as ws:
        msg = ws.receive_json()
        assert msg["session_id"] == session_id
        assert len(msg["frame_b64"]) > 100
        assert "stats" in msg
        assert msg["stats"]["frame_count"] >= 1

    # 4. Update config live (switch to split view & toggle GMC)
    r = client.put(
        f"/api/sessions/{session_id}/config",
        json={
            "detector_mode": "mock",
            "view_mode": "split",
            "enable_gmc": False,
            "conf_thresh": 0.3,
            "track_thresh": 0.5,
        },
    )
    assert r.status_code == 200
    assert r.json()["config"]["view_mode"] == "split"

    # 5. Export CSV report
    r = client.get(f"/api/sessions/{session_id}/export")
    assert r.status_code == 200
    assert "text/csv" in r.headers["content-type"]
    assert "单元测试任务" in r.content.decode("utf-8-sig")

    # 6. Stop & list history
    r = client.post(f"/api/sessions/{session_id}/stop")
    assert r.status_code == 200
    assert r.json()["status"] == "completed"

    r = client.get("/api/sessions")
    assert r.status_code == 200
    assert any(item["id"] == session_id for item in r.json())
