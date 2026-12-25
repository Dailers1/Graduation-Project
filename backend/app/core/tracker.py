"""ByteTrack multi-object tracker with optional Sparse Optical Flow GMC for UAV cameras."""

from __future__ import annotations

from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import linear_sum_assignment

try:
    import cv2  # type: ignore
except Exception:  # pragma: no cover - optional on lightweight Windows setups
    cv2 = None

from .types import VEHICLE_CLASSES, Detection, TrackedObject


def _compute_iou_matrix(boxes_a: np.ndarray, boxes_b: np.ndarray) -> np.ndarray:
    """Compute pairwise IoU matrix between boxes_a [M, 4] and boxes_b [N, 4]."""
    if len(boxes_a) == 0 or len(boxes_b) == 0:
        return np.zeros((len(boxes_a), len(boxes_b)), dtype=np.float32)

    xa1, ya1, xa2, ya2 = np.split(boxes_a, 4, axis=1)
    xb1, yb1, xb2, yb2 = np.split(boxes_b, 4, axis=1)

    inter_x1 = np.maximum(xa1, xb1.T)
    inter_y1 = np.maximum(ya1, yb1.T)
    inter_x2 = np.minimum(xa2, xb2.T)
    inter_y2 = np.minimum(ya2, yb2.T)

    inter_w = np.maximum(0.0, inter_x2 - inter_x1)
    inter_h = np.maximum(0.0, inter_y2 - inter_y1)
    inter_area = inter_w * inter_h

    area_a = np.maximum(0.0, xa2 - xa1) * np.maximum(0.0, ya2 - ya1)
    area_b = np.maximum(0.0, xb2 - xb1) * np.maximum(0.0, yb2 - yb1)
    union = area_a + area_b.T - inter_area + 1e-6
    return (inter_area / union).astype(np.float32)


def _linear_assignment(
    iou_matrix: np.ndarray,
    match_thresh: float,
) -> Tuple[List[Tuple[int, int]], List[int], List[int]]:
    """Hungarian assignment using 1 - IoU cost with maximum cost threshold."""
    n_tracks, n_dets = iou_matrix.shape
    if n_tracks == 0 or n_dets == 0:
        return [], list(range(n_tracks)), list(range(n_dets))

    cost = 1.0 - iou_matrix
    row_ind, col_ind = linear_sum_assignment(cost)

    matches: List[Tuple[int, int]] = []
    matched_rows = set()
    matched_cols = set()
    for r, c in zip(row_ind, col_ind):
        if cost[r, c] <= match_thresh:
            matches.append((int(r), int(c)))
            matched_rows.add(int(r))
            matched_cols.add(int(c))

    unmatched_tracks = [i for i in range(n_tracks) if i not in matched_rows]
    unmatched_dets = [j for j in range(n_dets) if j not in matched_cols]
    return matches, unmatched_tracks, unmatched_dets


class SparseFlowGMC:
    """Lightweight Global Motion Compensation (GMC) using sparse Lucas-Kanade optical flow.

    Estimates the 2x3 affine camera motion matrix between consecutive frames so UAV drift
    or hover jitter does not break Kalman predictions for tiny vehicles.
    """

    def __init__(self, downscale: float = 0.5) -> None:
        self.downscale = downscale
        self.prev_gray: Optional[np.ndarray] = None
        self.prev_pts: Optional[np.ndarray] = None

    def reset(self) -> None:
        self.prev_gray = None
        self.prev_pts = None

    def compute_warp(self, frame_bgr: np.ndarray) -> np.ndarray:
        """Return 2x3 affine warp matrix mapping previous-frame coords to current frame."""
        identity = np.eye(2, 3, dtype=np.float32)
        if cv2 is None or not hasattr(cv2, "cvtColor"):
            return identity
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        if self.downscale != 1.0:
            gray = cv2.resize(
                gray,
                (max(16, int(gray.shape[1] * self.downscale)), max(16, int(gray.shape[0] * self.downscale))),
                interpolation=cv2.INTER_AREA,
            )

        pts = cv2.goodFeaturesToTrack(gray, maxCorners=120, qualityLevel=0.02, minDistance=12)
        if self.prev_gray is None or self.prev_pts is None or len(self.prev_pts) < 6:
            self.prev_gray = gray
            self.prev_pts = pts
            return identity

        curr_pts, status, _ = cv2.calcOpticalFlowPyrLK(self.prev_gray, gray, self.prev_pts, None)
        if curr_pts is None or status is None:
            self.prev_gray = gray
            self.prev_pts = pts
            return identity

        valid = status.flatten() == 1
        src = self.prev_pts[valid]
        dst = curr_pts[valid]
        self.prev_gray = gray
        self.prev_pts = pts

        if len(src) < 6:
            return identity

        warp, _ = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=3.0)
        if warp is None:
            return identity

        warp = warp.astype(np.float32)
        if self.downscale != 1.0:
            warp[0, 2] /= self.downscale
            warp[1, 2] /= self.downscale
        return warp


class _KalmanTrack:
    """Constant-velocity Kalman-smoothed track for a single vehicle."""

    def __init__(self, track_id: int, det: Detection, frame_id: int, max_trail: int = 40) -> None:
        self.track_id = track_id
        self.class_id = det.class_id
        self.class_name = det.class_name
        self.score = det.score
        self.frame_id = frame_id
        self.start_frame = frame_id
        self.time_since_update = 0
        self.hits = 1

        cx, cy, w, h = self._xyxy_to_xywh(det.bbox)
        # State: [cx, cy, w, h, vx, vy]
        self.state = np.array([cx, cy, w, h, 0.0, 0.0], dtype=np.float32)
        self.trajectory: Deque[Tuple[float, float]] = deque(maxlen=max_trail)
        self.trajectory.append((cx, cy))

    @staticmethod
    def _xyxy_to_xywh(bbox: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
        x1, y1, x2, y2 = bbox
        w = max(1.0, x2 - x1)
        h = max(1.0, y2 - y1)
        return x1 + w * 0.5, y1 + h * 0.5, w, h

    @property
    def bbox(self) -> Tuple[float, float, float, float]:
        cx, cy, w, h = self.state[:4]
        return (float(cx - w * 0.5), float(cy - h * 0.5), float(cx + w * 0.5), float(cy + h * 0.5))

    @property
    def center(self) -> Tuple[float, float]:
        return (float(self.state[0]), float(self.state[1]))

    @property
    def velocity(self) -> Tuple[float, float]:
        return (float(self.state[4]), float(self.state[5]))

    def apply_gmc(self, warp: np.ndarray) -> None:
        cx, cy = self.state[0], self.state[1]
        self.state[0] = warp[0, 0] * cx + warp[0, 1] * cy + warp[0, 2]
        self.state[1] = warp[1, 0] * cx + warp[1, 1] * cy + warp[1, 2]

    def predict(self) -> None:
        self.state[0] += self.state[4]
        self.state[1] += self.state[5]
        self.time_since_update += 1

    def update(self, det: Detection, frame_id: int) -> None:
        cx, cy, w, h = self._xyxy_to_xywh(det.bbox)
        prev_cx, prev_cy = self.state[0], self.state[1]

        # Exponential smoothing on velocity and size for jitter-resistant tiny boxes
        alpha_v = 0.55
        alpha_s = 0.70
        new_vx = cx - prev_cx
        new_vy = cy - prev_cy
        self.state[4] = alpha_v * new_vx + (1.0 - alpha_v) * self.state[4]
        self.state[5] = alpha_v * new_vy + (1.0 - alpha_v) * self.state[5]
        self.state[0] = cx
        self.state[1] = cy
        self.state[2] = alpha_s * w + (1.0 - alpha_s) * self.state[2]
        self.state[3] = alpha_s * h + (1.0 - alpha_s) * self.state[3]

        self.score = det.score
        self.class_id = det.class_id
        self.class_name = det.class_name or VEHICLE_CLASSES.get(det.class_id, f"cls_{det.class_id}")
        self.frame_id = frame_id
        self.time_since_update = 0
        self.hits += 1
        self.trajectory.append((cx, cy))

    def to_tracked_object(self) -> TrackedObject:
        vx, vy = self.velocity
        speed = float(np.hypot(vx, vy))
        return TrackedObject(
            track_id=self.track_id,
            bbox=self.bbox,
            score=self.score,
            class_id=self.class_id,
            class_name=self.class_name,
            center=self.center,
            velocity=(vx, vy),
            speed_px=round(speed, 2),
            trajectory=list(self.trajectory),
        )


class ByteTracker:
    """Two-stage ByteTrack implementation tailored for tiny UAV vehicle tracking."""

    def __init__(
        self,
        track_thresh: float = 0.5,
        low_thresh: float = 0.15,
        match_thresh: float = 0.8,
        second_match_thresh: float = 0.6,
        track_buffer: int = 30,
        enable_gmc: bool = True,
    ) -> None:
        self.track_thresh = track_thresh
        self.low_thresh = low_thresh
        self.match_thresh = match_thresh
        self.second_match_thresh = second_match_thresh
        self.track_buffer = track_buffer
        self.enable_gmc = enable_gmc

        self._next_id = 1
        self._frame_id = 0
        self._tracked: List[_KalmanTrack] = []
        self._lost: List[_KalmanTrack] = []
        self._gmc = SparseFlowGMC()

    def reset(self) -> None:
        self._next_id = 1
        self._frame_id = 0
        self._tracked.clear()
        self._lost.clear()
        self._gmc.reset()

    def update(
        self,
        detections: List[Detection],
        frame_bgr: Optional[np.ndarray] = None,
    ) -> List[TrackedObject]:
        self._frame_id += 1

        # Optional camera motion compensation for UAV movement/jitter
        warp = None
        if self.enable_gmc and frame_bgr is not None:
            warp = self._gmc.compute_warp(frame_bgr)

        active_pool = self._tracked + self._lost
        for trk in active_pool:
            if warp is not None:
                trk.apply_gmc(warp)
            trk.predict()

        high_dets = [d for d in detections if d.score >= self.track_thresh]
        low_dets = [d for d in detections if self.low_thresh <= d.score < self.track_thresh]

        # Stage 1: associate active + lost tracks with high-confidence detections
        pool_boxes = np.array([t.bbox for t in active_pool], dtype=np.float32) if active_pool else np.empty((0, 4))
        high_boxes = np.array([d.bbox for d in high_dets], dtype=np.float32) if high_dets else np.empty((0, 4))
        iou_1 = _compute_iou_matrix(pool_boxes, high_boxes)
        matches_1, unmatched_pool_idx, unmatched_high_idx = _linear_assignment(iou_1, self.match_thresh)

        refound_or_active: List[_KalmanTrack] = []
        for t_idx, d_idx in matches_1:
            trk = active_pool[t_idx]
            trk.update(high_dets[d_idx], self._frame_id)
            refound_or_active.append(trk)

        # Stage 2 (ByteTrack core): match remaining *currently tracked* tracks with low-score detections
        rem_tracked = [active_pool[i] for i in unmatched_pool_idx if active_pool[i] in self._tracked]
        rem_lost = [active_pool[i] for i in unmatched_pool_idx if active_pool[i] in self._lost]

        rem_boxes = np.array([t.bbox for t in rem_tracked], dtype=np.float32) if rem_tracked else np.empty((0, 4))
        low_boxes = np.array([d.bbox for d in low_dets], dtype=np.float32) if low_dets else np.empty((0, 4))
        iou_2 = _compute_iou_matrix(rem_boxes, low_boxes)
        matches_2, still_unmatched_tracked_idx, _ = _linear_assignment(iou_2, self.second_match_thresh)

        for t_idx, d_idx in matches_2:
            trk = rem_tracked[t_idx]
            trk.update(low_dets[d_idx], self._frame_id)
            refound_or_active.append(trk)

        # Unmatched tracks move to lost pool
        new_lost: List[_KalmanTrack] = []
        for idx in still_unmatched_tracked_idx:
            trk = rem_tracked[idx]
            if trk.time_since_update <= self.track_buffer:
                new_lost.append(trk)
        for trk in rem_lost:
            if trk.time_since_update <= self.track_buffer:
                new_lost.append(trk)

        # Initialize new tracks from unmatched high-confidence detections
        for d_idx in unmatched_high_idx:
            new_trk = _KalmanTrack(self._next_id, high_dets[d_idx], self._frame_id)
            self._next_id += 1
            refound_or_active.append(new_trk)

        self._tracked = refound_or_active
        self._lost = new_lost

        return [t.to_tracked_object() for t in self._tracked]
