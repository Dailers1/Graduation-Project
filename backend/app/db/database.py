"""SQLite storage layer for monitoring sessions and historical traffic reports."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "traffic_monitor.db"


class Database:
    """Thread-safe lightweight SQLite wrapper."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS monitoring_sessions (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    detector_mode TEXT NOT NULL,
                    remote_api_url TEXT DEFAULT '',
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    ended_at TEXT DEFAULT '',
                    total_frames INTEGER DEFAULT 0,
                    unique_vehicles INTEGER DEFAULT 0,
                    total_in INTEGER DEFAULT 0,
                    total_out INTEGER DEFAULT 0,
                    avg_speed_px REAL DEFAULT 0.0,
                    class_counts_json TEXT DEFAULT '[]',
                    alerts_json TEXT DEFAULT '[]',
                    config_json TEXT DEFAULT '{}'
                )
                """
            )
            conn.commit()

    def create_session(
        self,
        session_id: str,
        name: str,
        source_type: str,
        detector_mode: str,
        remote_api_url: str,
        config: Dict[str, Any],
    ) -> Dict[str, Any]:
        now_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO monitoring_sessions (
                    id, name, source_type, detector_mode, remote_api_url,
                    status, created_at, config_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    name,
                    source_type,
                    detector_mode,
                    remote_api_url,
                    "running",
                    now_str,
                    json.dumps(config, ensure_ascii=False),
                ),
            )
            conn.commit()
        return self.get_session(session_id) or {}

    def update_session_stats(
        self,
        session_id: str,
        stats: Dict[str, Any],
        detector_mode: Optional[str] = None,
        remote_api_url: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
        status: Optional[str] = None,
    ) -> None:
        with self._connect() as conn:
            fields = [
                "total_frames = ?",
                "unique_vehicles = ?",
                "total_in = ?",
                "total_out = ?",
                "avg_speed_px = ?",
                "class_counts_json = ?",
                "alerts_json = ?",
            ]
            params: List[Any] = [
                int(stats.get("frame_count", 0)),
                int(stats.get("unique_vehicles", 0)),
                int(stats.get("total_in", 0)),
                int(stats.get("total_out", 0)),
                float(stats.get("avg_speed_px", 0.0)),
                json.dumps(stats.get("class_counts", []), ensure_ascii=False),
                json.dumps(stats.get("alerts", []), ensure_ascii=False),
            ]
            if detector_mode is not None:
                fields.append("detector_mode = ?")
                params.append(detector_mode)
            if remote_api_url is not None:
                fields.append("remote_api_url = ?")
                params.append(remote_api_url)
            if config is not None:
                fields.append("config_json = ?")
                params.append(json.dumps(config, ensure_ascii=False))
            if status is not None:
                fields.append("status = ?")
                params.append(status)
                if status == "completed":
                    fields.append("ended_at = ?")
                    params.append(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()))

            params.append(session_id)
            conn.execute(
                f"UPDATE monitoring_sessions SET {', '.join(fields)} WHERE id = ?",
                params,
            )
            conn.commit()

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["class_counts"] = json.loads(d.pop("class_counts_json", "[]") or "[]")
        d["alerts"] = json.loads(d.pop("alerts_json", "[]") or "[]")
        d["config"] = json.loads(d.pop("config_json", "{}") or "{}")
        return d

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM monitoring_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            return self._row_to_dict(row) if row else None

    def list_sessions(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM monitoring_sessions ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_dict(r) for r in rows]

    def delete_session(self, session_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM monitoring_sessions WHERE id = ?", (session_id,))
            conn.commit()
            return cur.rowcount > 0
