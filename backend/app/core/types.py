"""Core domain types for the UAV multi-modal tiny vehicle flow monitoring system."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

VEHICLE_CLASSES: Dict[int, str] = {
    0: "car",
    1: "truck",
    2: "bus",
    3: "van",
    4: "freight_car",
}

VEHICLE_LABELS_ZH: Dict[str, str] = {
    "car": "小汽车",
    "truck": "卡车",
    "bus": "公交车",
    "van": "面包车",
    "freight_car": "货车",
}

# BGR colors for OpenCV drawing (high contrast on both RGB and thermal views)
VEHICLE_COLORS_BGR: Dict[str, Tuple[int, int, int]] = {
    "car": (255, 210, 60),        # Cyan-blue
    "truck": (60, 140, 255),      # Orange
    "bus": (120, 235, 90),        # Green
    "van": (235, 130, 255),       # Magenta
    "freight_car": (90, 90, 255), # Red-coral
}


@dataclass
class Detection:
    """Single horizontal bounding box detection in pixel coordinates [x1, y1, x2, y2]."""

    bbox: Tuple[float, float, float, float]
    score: float
    class_id: int
    class_name: str = ""

    def __post_init__(self) -> None:
        if not self.class_name:
            self.class_name = VEHICLE_CLASSES.get(self.class_id, f"cls_{self.class_id}")


@dataclass
class TrackedObject:
    """Tracked vehicle state produced by ByteTrack."""

    track_id: int
    bbox: Tuple[float, float, float, float]
    score: float
    class_id: int
    class_name: str
    center: Tuple[float, float]
    velocity: Tuple[float, float] = (0.0, 0.0)
    speed_px: float = 0.0
    trajectory: List[Tuple[float, float]] = field(default_factory=list)


@dataclass
class CountingLine:
    """Virtual counting line defined in normalized [0, 1] coordinates."""

    id: str
    name: str
    p1: Tuple[float, float]
    p2: Tuple[float, float]


@dataclass
class RoiZone:
    """Polygonal region of interest defined in normalized [0, 1] coordinates."""

    id: str
    name: str
    polygon: List[Tuple[float, float]]
    congestion_threshold: int = 8
