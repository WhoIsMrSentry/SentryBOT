"""Brings a camera picture into the shape the vision model sees best.

Measured with the model on the PC (2026-12-26): in a 16:9 picture it overlooks small things and points beside them,
in a 640x480 one it finds them and is right within 1 % of the picture. The rest of the canvas stays grey.
Small things are found more often in two enlarged halves (13 of 13) than in the whole wide picture (11 of 13).
"""
from __future__ import annotations

import math
from typing import Any, List, Tuple

_GREY = 114
_SHAPE = 4 / 3


def picture_share(frame: Any) -> Tuple[float, float]:
    """The part of the canvas' width and height that the picture covers."""
    wide = frame.shape[1] / frame.shape[0] / _SHAPE
    return min(1.0, wide), min(1.0, 1 / wide)


def fit_picture(frame: Any, width: int = 640) -> Any:
    """The whole picture, not squeezed, at the top left of a 4:3 canvas."""
    import cv2
    import numpy as np

    canvas_w, canvas_h = int(width), round(int(width) / _SHAPE)
    share_x, share_y = picture_share(frame)
    size = max(1, round(canvas_w * share_x)), max(1, round(canvas_h * share_y))
    if size != (frame.shape[1], frame.shape[0]):
        shrinks = size[0] < frame.shape[1]
        frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA if shrinks else cv2.INTER_LINEAR)
    if size == (canvas_w, canvas_h):
        return frame
    canvas = np.full((canvas_h, canvas_w, *frame.shape[2:]), _GREY, frame.dtype)
    canvas[: size[1], : size[0]] = frame
    return canvas


def pieces(frame: Any) -> List[Tuple[Any, float, float]]:
    """A wide picture as overlapping 4:3 parts, each with its left edge and its width as parts of the whole."""
    height, width = frame.shape[:2]
    part = min(width, round(height * _SHAPE))
    count = max(1, math.ceil(width / part - 0.05))
    step = (width - part) / max(1, count - 1)
    lefts = [round(i * step) for i in range(count)]
    return [(frame[:, left : left + part], left / width, part / width) for left in lefts]


__all__ = ["fit_picture", "picture_share", "pieces"]
