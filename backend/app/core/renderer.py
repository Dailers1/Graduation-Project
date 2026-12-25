"""Pillow-based frame renderer for RGB, IR, fused, and split-screen drone monitoring views."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

from .detector import apply_inferno_colormap
from .types import CountingLine, RoiZone, TrackedObject

# High-contrast RGB colors for vehicle classes
VEHICLE_COLORS_RGB: Dict[str, Tuple[int, int, int]] = {
    "car": (56, 210, 255),
    "truck": (255, 148, 56),
    "bus": (90, 235, 120),
    "van": (235, 130, 255),
    "freight_car": (255, 92, 92),
}


def render_monitoring_frame(
    rgb_frame: np.ndarray,
    ir_frame: Optional[np.ndarray],
    tracks: List[TrackedObject],
    lines: List[CountingLine],
    rois: List[RoiZone],
    line_counts: Dict[str, Dict[str, int]],
    congested_roi_ids: Optional[set] = None,
    view_mode: str = "fused",
    show_trails: bool = True,
) -> np.ndarray:
    """Render annotated RGB monitoring frame for the selected display mode."""
    h, w = rgb_frame.shape[:2]
    congested_roi_ids = congested_roi_ids or set()

    if ir_frame is None:
        gray = np.mean(rgb_frame, axis=2).astype(np.uint8)
        ir_vis = apply_inferno_colormap(gray)
    else:
        if ir_frame.shape[:2] != (h, w):
            ir_vis = np.asarray(Image.fromarray(ir_frame).resize((w, h), Image.BILINEAR), dtype=np.uint8)
        else:
            ir_vis = ir_frame.copy()

    if view_mode == "rgb":
        img = Image.fromarray(rgb_frame).convert("RGBA")
        _draw_overlays(img, tracks, lines, rois, line_counts, congested_roi_ids, show_trails)
        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    if view_mode == "ir":
        img = Image.fromarray(ir_vis).convert("RGBA")
        _draw_overlays(img, tracks, lines, rois, line_counts, congested_roi_ids, show_trails)
        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    if view_mode == "split":
        left = Image.fromarray(rgb_frame).convert("RGBA")
        right = Image.fromarray(ir_vis).convert("RGBA")
        _draw_overlays(left, tracks, lines, rois, line_counts, congested_roi_ids, show_trails)
        _draw_overlays(right, tracks, lines, rois, line_counts, congested_roi_ids, show_trails)
        ImageDraw.Draw(left).rectangle([10, 10, 128, 34], fill=(9, 15, 29, 190))
        ImageDraw.Draw(left).text((18, 16), "RGB Visible", fill=(255, 255, 255, 255))
        ImageDraw.Draw(right).rectangle([10, 10, 120, 34], fill=(9, 15, 29, 190))
        ImageDraw.Draw(right).text((18, 16), "Thermal IR", fill=(120, 230, 255, 255))

        combined = np.hstack([np.asarray(left.convert("RGB")), np.asarray(right.convert("RGB"))])
        resized = Image.fromarray(combined).resize((w, h), Image.BILINEAR)
        return np.asarray(resized, dtype=np.uint8)

    # Default: fused weighted blend
    fused = np.clip(rgb_frame.astype(np.float32) * 0.68 + ir_vis.astype(np.float32) * 0.32, 0, 255).astype(np.uint8)
    img = Image.fromarray(fused).convert("RGBA")
    _draw_overlays(img, tracks, lines, rois, line_counts, congested_roi_ids, show_trails)
    return np.asarray(img.convert("RGB"), dtype=np.uint8)


def _draw_overlays(
    img: Image.Image,
    tracks: List[TrackedObject],
    lines: List[CountingLine],
    rois: List[RoiZone],
    line_counts: Dict[str, Dict[str, int]],
    congested_roi_ids: set,
    show_trails: bool,
) -> None:
    w, h = img.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    # 1. ROI zones
    for roi in rois:
        if len(roi.polygon) < 3:
            continue
        pts = [(int(px * w), int(py * h)) for px, py in roi.polygon]
        is_congested = roi.id in congested_roi_ids
        fill = (239, 68, 68, 48) if is_congested else (245, 195, 45, 36)
        outline = (239, 68, 68, 230) if is_congested else (245, 195, 45, 220)
        odraw.polygon(pts, fill=fill, outline=outline)

    # 2. Virtual counting lines
    for line in lines:
        p1 = (int(line.p1[0] * w), int(line.p1[1] * h))
        p2 = (int(line.p2[0] * w), int(line.p2[1] * h))
        odraw.line([p1, p2], fill=(40, 235, 165, 245), width=3)
        odraw.ellipse([p1[0] - 4, p1[1] - 4, p1[0] + 4, p1[1] + 4], fill=(40, 235, 165, 255))
        odraw.ellipse([p2[0] - 4, p2[1] - 4, p2[0] + 4, p2[1] + 4], fill=(40, 235, 165, 255))
        lc = line_counts.get(line.id, {"in": 0, "out": 0})
        mid = ((p1[0] + p2[0]) // 2 + 8, (p1[1] + p2[1]) // 2 - 14)
        txt = f"IN:{lc.get('in', 0)} OUT:{lc.get('out', 0)}"
        odraw.rectangle([mid[0] - 4, mid[1] - 2, mid[0] + len(txt) * 7 + 6, mid[1] + 14], fill=(9, 15, 29, 195))
        odraw.text(mid, txt, fill=(60, 255, 185, 255))

    # 3. Tracked vehicles & trajectory trails
    for trk in tracks:
        col = VEHICLE_COLORS_RGB.get(trk.class_name, (80, 220, 255))
        col_a = (*col, 245)
        x1, y1, x2, y2 = [int(v) for v in trk.bbox]
        odraw.rectangle([x1, y1, x2, y2], outline=col_a, width=2)

        label = f"#{trk.track_id} {trk.class_name} {trk.score:.2f}"
        ty = max(2, y1 - 14)
        odraw.rectangle([x1, ty, x1 + len(label) * 6 + 6, ty + 13], fill=(*col, 220))
        odraw.text((x1 + 3, ty + 1), label, fill=(14, 18, 26, 255))

        if show_trails and len(trk.trajectory) >= 2:
            trail_pts = [(int(px), int(py)) for px, py in trk.trajectory[-20:]]
            odraw.line(trail_pts, fill=(*col, 190), width=2)

    img.alpha_composite(overlay)
