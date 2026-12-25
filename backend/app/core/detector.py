"""Multi-modal detector abstraction: Remote GPU API, local ONNX, and Mock demo generator.

Uses Pillow + NumPy for frame synthesis and JPEG encoding so the local demo platform
runs reliably even without OpenCV native DLLs.
"""

from __future__ import annotations

import base64
import io
import math
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional, Tuple

import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .types import VEHICLE_CLASSES, Detection


def encode_rgb_jpeg_b64(frame_rgb: np.ndarray, quality: int = 82) -> str:
    """Encode an HxWx3 RGB uint8 numpy array to a JPEG base64 string."""
    img = Image.fromarray(frame_rgb)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def apply_inferno_colormap(gray: np.ndarray) -> np.ndarray:
    """Fast pure-NumPy thermal colormap (dark indigo -> purple -> orange -> bright yellow)."""
    norm = gray.astype(np.float32) / 255.0
    r = np.clip(norm * 2.2 - 0.15, 0.0, 1.0)
    g = np.clip(norm * 2.4 - 0.75, 0.0, 1.0) ** 1.2
    b = np.clip(np.sin(norm * math.pi) * 0.85 + (norm > 0.85) * (norm - 0.85) * 4.0, 0.0, 1.0)
    return (np.stack([r, g, b], axis=-1) * 255.0).astype(np.uint8)


def _nms_xyxy(boxes: np.ndarray, scores: np.ndarray, iou_thresh: float) -> List[int]:
    """Pure-NumPy Non-Maximum Suppression."""
    if len(scores) == 0:
        return []
    order = scores.argsort()[::-1]
    keep: List[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        rest = order[1:]
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        area_i = max(1e-6, (boxes[i, 2] - boxes[i, 0]) * (boxes[i, 3] - boxes[i, 1]))
        area_r = np.maximum(1e-6, (boxes[rest, 2] - boxes[rest, 0]) * (boxes[rest, 3] - boxes[rest, 1]))
        iou = inter / (area_i + area_r - inter + 1e-6)
        order = rest[iou <= iou_thresh]
    return keep


class BaseDualDetector(ABC):
    """Unified detector interface decoupling platform UI/tracking from inference backend."""

    mode_name: str = "base"

    @abstractmethod
    def detect(
        self,
        rgb_frame: np.ndarray,
        ir_frame: Optional[np.ndarray] = None,
        conf_thresh: float = 0.25,
    ) -> List[Detection]:
        """Run detection on an RGB frame and optional aligned IR frame."""


class RemoteApiDetector(BaseDualDetector):
    """Calls a remote GPU inference API (e.g. cloud server hosting dual-branch YOLO11)."""

    mode_name = "remote_api"

    def __init__(self, api_url: str, api_key: str = "", timeout: float = 5.0) -> None:
        self.api_url = api_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._client = httpx.Client(timeout=timeout)

    def detect(
        self,
        rgb_frame: np.ndarray,
        ir_frame: Optional[np.ndarray] = None,
        conf_thresh: float = 0.25,
    ) -> List[Detection]:
        if not self.api_url:
            return []

        payload = {
            "rgb_b64": encode_rgb_jpeg_b64(rgb_frame),
            "ir_b64": encode_rgb_jpeg_b64(ir_frame) if ir_frame is not None else None,
            "conf_thresh": conf_thresh,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        resp = self._client.post(self.api_url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()

        detections: List[Detection] = []
        for item in data.get("detections", []):
            bbox = item["bbox"]
            score = float(item["score"])
            if score < conf_thresh:
                continue
            cls_id = int(item.get("class_id", 0))
            cls_name = item.get("class_name") or VEHICLE_CLASSES.get(cls_id, f"cls_{cls_id}")
            detections.append(
                Detection(
                    bbox=(float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])),
                    score=score,
                    class_id=cls_id,
                    class_name=cls_name,
                )
            )
        return detections

    def close(self) -> None:
        self._client.close()


class OnnxDualDetector(BaseDualDetector):
    """Local CPU/DirectML ONNX Runtime detector for exported dual-branch YOLO11 models."""

    mode_name = "onnx"

    def __init__(
        self,
        model_path: str,
        input_size: Tuple[int, int] = (640, 640),
        iou_thresh: float = 0.45,
    ) -> None:
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise RuntimeError(
                "onnxruntime is not installed. Run `pip install onnxruntime` to use ONNX mode."
            ) from exc

        self.model_path = model_path
        self.input_size = input_size
        self.iou_thresh = iou_thresh
        self.session = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
        self.input_names = [inp.name for inp in self.session.get_inputs()]

    def _preprocess(self, frame_rgb: np.ndarray) -> np.ndarray:
        h, w = self.input_size
        resized = np.asarray(Image.fromarray(frame_rgb).resize((w, h), Image.BILINEAR), dtype=np.float32) / 255.0
        return np.transpose(resized, (2, 0, 1))[None, ...]

    def detect(
        self,
        rgb_frame: np.ndarray,
        ir_frame: Optional[np.ndarray] = None,
        conf_thresh: float = 0.25,
    ) -> List[Detection]:
        orig_h, orig_w = rgb_frame.shape[:2]
        rgb_in = self._preprocess(rgb_frame)
        if ir_frame is None:
            gray = np.mean(rgb_frame, axis=2, keepdims=True).astype(np.uint8)
            ir_frame = np.repeat(gray, 3, axis=2)
        ir_in = self._preprocess(ir_frame)

        if len(self.input_names) >= 2:
            feed = {self.input_names[0]: rgb_in, self.input_names[1]: ir_in}
        else:
            expected_c = self.session.get_inputs()[0].shape[1]
            if expected_c == 6:
                feed = {self.input_names[0]: np.concatenate([rgb_in, ir_in], axis=1)}
            else:
                feed = {self.input_names[0]: rgb_in}

        outputs = self.session.run(None, feed)[0]
        preds = np.squeeze(outputs, axis=0)
        if preds.ndim == 2 and preds.shape[0] < preds.shape[1]:
            preds = preds.T

        if preds.shape[0] == 0:
            return []

        boxes_xywh = preds[:, :4]
        cls_scores = preds[:, 4:]
        class_ids = np.argmax(cls_scores, axis=1)
        scores = cls_scores[np.arange(len(preds)), class_ids]

        keep = scores >= conf_thresh
        boxes_xywh = boxes_xywh[keep]
        scores = scores[keep]
        class_ids = class_ids[keep]
        if len(scores) == 0:
            return []

        scale_x = orig_w / float(self.input_size[1])
        scale_y = orig_h / float(self.input_size[0])
        x1 = np.clip((boxes_xywh[:, 0] - boxes_xywh[:, 2] / 2.0) * scale_x, 0, orig_w)
        y1 = np.clip((boxes_xywh[:, 1] - boxes_xywh[:, 3] / 2.0) * scale_y, 0, orig_h)
        x2 = np.clip((boxes_xywh[:, 0] + boxes_xywh[:, 2] / 2.0) * scale_x, 0, orig_w)
        y2 = np.clip((boxes_xywh[:, 1] + boxes_xywh[:, 3] / 2.0) * scale_y, 0, orig_h)

        xyxy = np.stack([x1, y1, x2, y2], axis=1)
        indices = _nms_xyxy(xyxy, scores, self.iou_thresh)

        return [
            Detection(
                bbox=(float(x1[idx]), float(y1[idx]), float(x2[idx]), float(y2[idx])),
                score=float(scores[idx]),
                class_id=int(class_ids[idx]),
            )
            for idx in indices
        ]


@dataclass
class _SimVehicle:
    x: float
    y: float
    vx: float
    vy: float
    w: float
    h: float
    class_id: int
    color_rgb: Tuple[int, int, int]


class MockDroneTrafficSource:
    """Synthetic dual-modal (RGB + Thermal IR) drone highway traffic generator."""

    def __init__(
        self,
        width: int = 960,
        height: int = 540,
        night_mode: bool = False,
        seed: int = 42,
    ) -> None:
        self.width = width
        self.height = height
        self.night_mode = night_mode
        self.rng = random.Random(seed)
        self.frame_idx = 0
        self.vehicles: List[_SimVehicle] = []
        self._init_scene()

    def _init_scene(self) -> None:
        self.lane_ys = [
            self.height * 0.34,
            self.height * 0.43,
            self.height * 0.57,
            self.height * 0.66,
        ]
        for _ in range(14):
            self._spawn_vehicle(random_x=True)

    def _spawn_vehicle(self, random_x: bool = False) -> None:
        lane_idx = self.rng.randrange(len(self.lane_ys))
        lane_y = self.lane_ys[lane_idx] + self.rng.uniform(-4.0, 4.0)
        going_right = lane_idx < 2

        cls_id = self.rng.choices([0, 1, 2, 3, 4], weights=[58, 12, 8, 12, 10], k=1)[0]
        size_map = {
            0: (28, 15),
            1: (44, 19),
            2: (52, 20),
            3: (34, 17),
            4: (48, 20),
        }
        vw, vh = size_map[cls_id]
        base_speed = self.rng.uniform(2.6, 5.2) if cls_id in (0, 3) else self.rng.uniform(2.0, 3.6)
        vx = base_speed if going_right else -base_speed
        vy = self.rng.uniform(-0.08, 0.08)

        if random_x:
            x = self.rng.uniform(30, self.width - 30)
        else:
            x = -vw if going_right else self.width + vw

        palette = [
            (230, 225, 225),
            (215, 75, 65),
            (75, 150, 195),
            (115, 105, 95),
            (215, 175, 65),
            (195, 190, 180),
        ]
        self.vehicles.append(
            _SimVehicle(
                x=x,
                y=lane_y,
                vx=vx,
                vy=vy,
                w=vw,
                h=vh,
                class_id=cls_id,
                color_rgb=self.rng.choice(palette),
            )
        )

    def next_frame(self, conf_thresh: float = 0.25) -> Tuple[np.ndarray, np.ndarray, List[Detection]]:
        self.frame_idx += 1

        if len(self.vehicles) < 18 and self.rng.random() < 0.22:
            self._spawn_vehicle(random_x=False)

        alive: List[_SimVehicle] = []
        for v in self.vehicles:
            v.x += v.vx
            v.y = max(self.height * 0.28, min(self.height * 0.72, v.y + v.vy))
            if -80 <= v.x <= self.width + 80:
                alive.append(v)
        self.vehicles = alive

        bg_col = (26, 28, 34) if self.night_mode else (58, 74, 56)
        road_col = (38, 40, 46) if self.night_mode else (68, 70, 76)
        line_col = (115, 120, 128) if self.night_mode else (195, 198, 204)
        median_col = (210, 165, 45)

        rgb_img = Image.new("RGB", (self.width, self.height), bg_col)
        rgb_draw = ImageDraw.Draw(rgb_img)

        road_top = int(self.height * 0.27)
        road_bot = int(self.height * 0.73)
        rgb_draw.rectangle([0, road_top, self.width, road_bot], fill=road_col)
        rgb_draw.line([0, road_top + 3, self.width, road_top + 3], fill=line_col, width=2)
        rgb_draw.line([0, road_bot - 3, self.width, road_bot - 3], fill=line_col, width=2)

        mid_y = self.height // 2
        rgb_draw.line([0, mid_y - 2, self.width, mid_y - 2], fill=median_col, width=2)
        rgb_draw.line([0, mid_y + 2, self.width, mid_y + 2], fill=median_col, width=2)

        for dash_y in (int(self.height * 0.385), int(self.height * 0.615)):
            for dx in range(0, self.width, 46):
                rgb_draw.line([dx, dash_y, dx + 22, dash_y], fill=line_col, width=1)

        ir_img = Image.new("L", (self.width, self.height), 42)
        ir_draw = ImageDraw.Draw(ir_img)
        ir_draw.rectangle([0, road_top, self.width, road_bot], fill=68)

        detections: List[Detection] = []
        jitter_x = math.sin(self.frame_idx * 0.15) * 1.2
        jitter_y = math.cos(self.frame_idx * 0.11) * 0.8

        for v in self.vehicles:
            cx = v.x + jitter_x
            cy = v.y + jitter_y
            x1 = int(cx - v.w / 2)
            y1 = int(cy - v.h / 2)
            x2 = int(cx + v.w / 2)
            y2 = int(cy + v.h / 2)

            body_col = (
                tuple(max(18, int(c * 0.42)) for c in v.color_rgb)
                if self.night_mode
                else v.color_rgb
            )
            rgb_draw.rectangle([x1, y1, x2, y2], fill=body_col, outline=(25, 25, 25))
            ws_x1 = x2 - int(v.w * 0.32) if v.vx > 0 else x1 + int(v.w * 0.14)
            ws_x2 = x2 - int(v.w * 0.14) if v.vx > 0 else x1 + int(v.w * 0.32)
            rgb_draw.rectangle([ws_x1, y1 + 2, ws_x2, y2 - 2], fill=(38, 45, 52))
            if self.night_mode:
                hl_x = x2 if v.vx > 0 else x1
                rgb_draw.ellipse([hl_x - 2, y1 + 1, hl_x + 2, y1 + 5], fill=(255, 245, 200))
                rgb_draw.ellipse([hl_x - 2, y2 - 5, hl_x + 2, y2 - 1], fill=(255, 245, 200))

            ir_draw.rectangle([x1, y1, x2, y2], fill=188)
            eng_x = x2 - 5 if v.vx > 0 else x1 + 5
            r = max(3, int(v.h * 0.32))
            ir_draw.ellipse([eng_x - r, int(cy) - r, eng_x + r, int(cy) + r], fill=248)

            if x2 > 6 and x1 < self.width - 6:
                score = self.rng.uniform(0.68, 0.96)
                if self.rng.random() < 0.06:
                    score = self.rng.uniform(0.28, 0.45)
                if score >= conf_thresh:
                    noise = self.rng.uniform(-1.5, 1.5)
                    detections.append(
                        Detection(
                            bbox=(
                                max(0.0, float(x1) + noise),
                                max(0.0, float(y1) + noise),
                                min(float(self.width), float(x2) + noise),
                                min(float(self.height), float(y2) + noise),
                            ),
                            score=round(score, 3),
                            class_id=v.class_id,
                        )
                    )

        ir_blur = np.asarray(ir_img.filter(ImageFilter.GaussianBlur(radius=1.4)), dtype=np.uint8)
        ir_color = apply_inferno_colormap(ir_blur)
        rgb_arr = np.asarray(rgb_img, dtype=np.uint8)
        return rgb_arr, ir_color, detections
