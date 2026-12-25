"""Red stays red: Picamera2 calls the blue-green-red order of OpenCV "RGB888"."""
from __future__ import annotations

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from modules.camera.services.frame_tools import from_picamera  # noqa: E402

RED = (0, 0, 255)  # as OpenCV keeps it


@pytest.mark.parametrize(("pixel_format", "delivered"), [("RGB888", RED), ("BGR888", RED[::-1])])
def test_a_red_picture_stays_red(pixel_format, delivered):
    frame = np.full((4, 4, 3), delivered, np.uint8)
    assert tuple(from_picamera(frame, pixel_format, "none")[0, 0]) == RED
