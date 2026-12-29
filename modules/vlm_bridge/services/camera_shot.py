"""One picture of the camera, why there is none, and whether two pictures show the same."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Optional, Sequence, Tuple

THUMB = (32, 24)
_STEP = 18  # shades of grey; less is camera noise


@dataclass
class Shot:
    frame: Any
    taken_at: float


def take_shot(processor: Any, dark_below: float) -> Tuple[Optional[Shot], str]:
    """The newest picture, or why nothing can be seen: "no_picture" or "dark"."""
    taken_at = time.time()
    frame = processor._grab_frame() if processor.is_local_camera_available() else None
    if frame is None:
        return None, "no_picture"
    if float(frame[::8, ::8].mean()) < float(dark_below):
        return None, "dark"
    return Shot(frame, taken_at), ""


def thumbnail(frame: Any) -> Any:
    import cv2
    import numpy as np

    small = cv2.resize(frame, THUMB, interpolation=cv2.INTER_AREA).astype(float).reshape(THUMB[1], THUMB[0], -1)
    grey = small.mean(axis=2)
    return grey - np.median(grey)  # a lamp or the camera's own exposure is no change


def changed_cells(one: Any, other: Any, without: Optional[Any] = None) -> int:
    """How many cells of two thumbnails differ; those in ``without`` do not count."""
    differs = abs(one - other) > _STEP
    return int((differs if without is None else differs & ~without).sum())


def cells_of_people(boxes: Sequence[Sequence[float]], frame: Any) -> Any:
    """The cells people may cover: a box is often only the face, so also the body around and below it."""
    import numpy as np

    covered = np.zeros((THUMB[1], THUMB[0]), bool)
    height, width = frame.shape[:2]
    for x1, y1, x2, y2 in boxes:
        aside = x2 - x1
        left, right = (round(x / width * THUMB[0]) for x in (x1 - aside, x2 + aside))
        covered[max(0, round((y1 - (y2 - y1) / 2) / height * THUMB[1])) :, max(0, left) : max(0, right)] = True
    return covered


__all__ = ["Shot", "cells_of_people", "changed_cells", "take_shot", "thumbnail"]
