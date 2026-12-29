"""Every setting of the camera does what it says: one frame rate, for every kind of camera, and CAM_* over both files."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any

import numpy as np

from modules.camera.config_loader import load_config
from modules.camera.services.capture import CameraCapture, CaptureConfig, FramePublisher
from modules.camera.services.from_config import capture_config, imx500_config
from modules.gateway.services.bootstrap_config import _agent_section


def test_one_frame_rate(monkeypatch: Any) -> None:
    monkeypatch.delenv("CAM_FPS", raising=False)
    cfg = load_config(None, {"fps_target": 12})
    assert capture_config(cfg, imx500_config(cfg)).target_fps == 12
    for place in (load_config(None), _agent_section("camera")):
        assert not {"frame_rate", "size"} & set(place["picamera2"]), "a second name for a setting that is never read"


def test_a_variable_comes_before_both_files(monkeypatch: Any) -> None:
    monkeypatch.setenv("CAM_FPS", "9")
    assert load_config(None, _agent_section("camera"))["fps_target"] == 9


def test_a_camera_that_keeps_its_own_pace_is_slowed_down() -> None:
    capture = CameraCapture(CaptureConfig(target_fps=20), FramePublisher())
    seen: list[float] = []
    capture.pub.set_raw_frame = lambda *_a, **_k: seen.append(time.monotonic())  # type: ignore[method-assign]

    def read() -> tuple[bool, Any]:
        time.sleep(0.004)
        return True, np.zeros((2, 2, 3), np.uint8)

    capture._cv2_cap = SimpleNamespace(read=read, release=lambda: None)
    thread = threading.Thread(target=capture._cv2_capture_loop, daemon=True)
    thread.start()
    time.sleep(1.0)
    capture._stop.set()
    thread.join(2.0)
    assert 14 <= len(seen) <= 22, len(seen)
