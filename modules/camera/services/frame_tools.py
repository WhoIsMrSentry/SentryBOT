"""Colour order, direction and pace of camera pictures. Also used by bridge_worker.py in the system's own Python."""
from __future__ import annotations

import time
from typing import Any

try:
    import cv2
except Exception:
    cv2 = None  # type: ignore


class Pace:
    """Lets at most ``fps`` pictures a second through: many cameras keep their own pace, whatever they were asked for."""

    def __init__(self, fps: float) -> None:
        self._pause_s, self._due = 1.0 / max(1.0, float(fps)), 0.0

    def passes(self) -> bool:
        now = time.monotonic()
        if now < self._due:
            return False
        self._due = max(self._due, now - self._pause_s) + self._pause_s
        return True


def apply_frame_flip(frame: Any, flip: str) -> Any:
    """Apply configured mirror/rotation to a frame, safely no-oping without cv2."""
    if frame is None or cv2 is None:
        return frame
    key = str(flip or "none").strip().lower()
    if key in {"h", "horizontal"}:
        return cv2.flip(frame, 1)
    if key in {"v", "vertical"}:
        return cv2.flip(frame, 0)
    if key in {"hv", "both", "180", "rotate180", "r180"}:
        return cv2.flip(frame, -1)
    if key in {"90", "rotate90", "r90"}:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if key in {"270", "rotate270", "r270"}:
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame


def from_picamera(frame: Any, pixel_format: str, flip: str) -> Any:
    # Picamera2 names its formats back to front: "RGB888" is already the blue-green-red order of OpenCV.
    if str(pixel_format).upper().startswith("BGR") and cv2 is not None:
        frame = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
    return apply_frame_flip(frame, flip)


def to_jpeg(frame: Any, quality: int) -> bytes:
    ok, encoded = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), max(1, min(100, int(quality)))])
    return encoded.tobytes() if ok else b""


def from_jpeg(picture: bytes) -> Any:
    import numpy as np

    return cv2.imdecode(np.frombuffer(picture, np.uint8), cv2.IMREAD_COLOR)
