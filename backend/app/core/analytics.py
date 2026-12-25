"""Traffic flow analytics: virtual line crossing, ROI density, speed, and congestion alerts."""

from __future__ import annotations

import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

import numpy as np

from .types import (
    VEHICLE_CLASSES,
    VEHICLE_LABELS_ZH,
    CountingLine,
    RoiZone,
    TrackedObject,
)


def _ccw(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _segments_intersect(
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    q1: Tuple[float, float],
    q2: Tuple[float, float],
) -> Tuple[bool, int]:
    """Return (intersected, direction) where direction is +1 (IN) or -1 (OUT).

    Handles exact-on-line center points (d1 == 0 or d2 == 0) so vehicles stepping
    directly onto the virtual line are never missed.
    """
    d1 = _ccw(q1[0], q1[1], q2[0], q2[1], p1[0], p1[1])
    d2 = _ccw(q1[0], q1[1], q2[0], q2[1], p2[0], p2[1])
    d3 = _ccw(p1[0], p1[1], p2[0], p2[1], q1[0], q1[1])
    d4 = _ccw(p1[0], p1[1], p2[0], p2[1], q2[0], q2[1])

    straddles_line = (d1 <= 0 and d2 > 0) or (d1 >= 0 and d2 < 0)
    within_segment = (d3 <= 0 and d4 >= 0) or (d3 >= 0 and d4 <= 0)
    if straddles_line and within_segment and (d1 != 0 or d2 != 0):
        direction = 1 if d2 > 0 else -1
        return True, direction
    return False, 0


def _polygon_area(pts: List[Tuple[float, float]]) -> float:
    """Shoelace formula for polygon area in square pixels."""
    n = len(pts)
    if n < 3:
        return 1.0
    area = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return max(1.0, abs(area) * 0.5)


def _point_in_polygon(pt: Tuple[float, float], poly: List[Tuple[float, float]]) -> bool:
    """Ray-casting point-in-polygon test (zero external dependencies)."""
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-9) + xi):
            inside = not inside
        j = i
    return inside


class TrafficAnalyzer:
    """Computes bidirectional line counts, per-class stats, ROI density, and congestion alerts."""

    def __init__(
        self,
        lines: Optional[List[CountingLine]] = None,
        rois: Optional[List[RoiZone]] = None,
        fps: float = 20.0,
    ) -> None:
        self.lines: List[CountingLine] = lines or [
            CountingLine(id="line-1", name="主干道计数线", p1=(0.50, 0.25), p2=(0.50, 0.75))
        ]
        self.rois: List[RoiZone] = rois or [
            RoiZone(
                id="roi-1",
                name="核心监测区",
                polygon=[(0.22, 0.28), (0.78, 0.28), (0.78, 0.72), (0.22, 0.72)],
                congestion_threshold=10,
            )
        ]
        self.fps = fps
        self.reset()

    def reset(self) -> None:
        self.frame_count = 0
        self.total_in = 0
        self.total_out = 0
        self.seen_track_ids: Set[int] = set()
        self.class_counts: Dict[str, int] = {name: 0 for name in VEHICLE_CLASSES.values()}
        self.line_counts: Dict[str, Dict[str, int]] = {
            line.id: {"in": 0, "out": 0} for line in self.lines
        }
        self._crossed_ids_by_line: Dict[str, Set[int]] = {line.id: set() for line in self.lines}
        self._prev_centers: Dict[int, Tuple[float, float]] = {}
        self._last_alert_ts: Dict[str, float] = {}
        self.alerts: Deque[Dict[str, Any]] = deque(maxlen=50)
        self.trend_history: Deque[Dict[str, Any]] = deque(maxlen=60)
        self._bucket_crossings = 0
        self._last_bucket_ts = time.time()

    def update_config(self, lines: List[CountingLine], rois: List[RoiZone]) -> None:
        self.lines = lines
        self.rois = rois
        for line in self.lines:
            self.line_counts.setdefault(line.id, {"in": 0, "out": 0})
            self._crossed_ids_by_line.setdefault(line.id, set())

    def update(
        self,
        tracks: List[TrackedObject],
        frame_width: int,
        frame_height: int,
    ) -> Dict[str, Any]:
        self.frame_count += 1
        now = time.time()

        # 1. Line crossing & unique vehicle class counting
        for trk in tracks:
            if trk.track_id not in self.seen_track_ids:
                self.seen_track_ids.add(trk.track_id)
                self.class_counts[trk.class_name] = self.class_counts.get(trk.class_name, 0) + 1

            prev_pt = self._prev_centers.get(trk.track_id)
            curr_pt = trk.center
            if prev_pt is not None:
                for line in self.lines:
                    if trk.track_id in self._crossed_ids_by_line.setdefault(line.id, set()):
                        continue
                    lp1 = (line.p1[0] * frame_width, line.p1[1] * frame_height)
                    lp2 = (line.p2[0] * frame_width, line.p2[1] * frame_height)
                    crossed, direction = _segments_intersect(prev_pt, curr_pt, lp1, lp2)
                    if crossed:
                        self._crossed_ids_by_line[line.id].add(trk.track_id)
                        self._bucket_crossings += 1
                        counts = self.line_counts.setdefault(line.id, {"in": 0, "out": 0})
                        if direction > 0:
                            counts["in"] += 1
                            self.total_in += 1
                        else:
                            counts["out"] += 1
                            self.total_out += 1
            self._prev_centers[trk.track_id] = curr_pt

        # 2. ROI zone density & congestion evaluation
        roi_stats: List[Dict[str, Any]] = []
        new_alerts: List[Dict[str, Any]] = []

        for roi in self.rois:
            if len(roi.polygon) < 3:
                continue
            pts = [(px * frame_width, py * frame_height) for px, py in roi.polygon]
            area_px = _polygon_area(pts)
            inside_tracks = [t for t in tracks if _point_in_polygon(t.center, pts)]
            count_in_roi = len(inside_tracks)
            avg_speed = (
                round(float(np.mean([t.speed_px for t in inside_tracks])), 2) if inside_tracks else 0.0
            )
            density = round(count_in_roi / (area_px / 10000.0), 3)
            congested = count_in_roi >= roi.congestion_threshold

            roi_stats.append(
                {
                    "id": roi.id,
                    "name": roi.name,
                    "vehicle_count": count_in_roi,
                    "density": density,
                    "avg_speed_px": avg_speed,
                    "threshold": roi.congestion_threshold,
                    "congested": congested,
                }
            )

            if congested and (now - self._last_alert_ts.get(roi.id, 0.0) >= 8.0):
                self._last_alert_ts[roi.id] = now
                alert = {
                    "timestamp": time.strftime("%H:%M:%S", time.localtime(now)),
                    "level": "warning",
                    "roi_id": roi.id,
                    "roi_name": roi.name,
                    "message": f"{roi.name} 车辆数达到 {count_in_roi} 辆（阈值 {roi.congestion_threshold}），触发拥堵预警",
                }
                self.alerts.appendleft(alert)
                new_alerts.append(alert)

        # 3. Trend bucket (every 2 seconds)
        if now - self._last_bucket_ts >= 2.0 or len(self.trend_history) == 0:
            self.trend_history.append(
                {
                    "time": time.strftime("%H:%M:%S", time.localtime(now)),
                    "active": len(tracks),
                    "crossings": self._bucket_crossings,
                    "total_flow": self.total_in + self.total_out,
                }
            )
            self._bucket_crossings = 0
            self._last_bucket_ts = now

        avg_global_speed = round(float(np.mean([t.speed_px for t in tracks])), 2) if tracks else 0.0

        return {
            "frame_count": self.frame_count,
            "active_vehicles": len(tracks),
            "unique_vehicles": len(self.seen_track_ids),
            "total_in": self.total_in,
            "total_out": self.total_out,
            "total_crossings": self.total_in + self.total_out,
            "avg_speed_px": avg_global_speed,
            "class_counts": [
                {
                    "key": k,
                    "label": VEHICLE_LABELS_ZH.get(k, k),
                    "count": self.class_counts.get(k, 0),
                }
                for k in VEHICLE_CLASSES.values()
            ],
            "line_counts": [
                {
                    "id": line.id,
                    "name": line.name,
                    "in": self.line_counts.get(line.id, {}).get("in", 0),
                    "out": self.line_counts.get(line.id, {}).get("out", 0),
                }
                for line in self.lines
            ],
            "roi_stats": roi_stats,
            "alerts": list(self.alerts)[:10],
            "new_alerts": new_alerts,
            "trend": list(self.trend_history),
        }
