"""The camera in the system's own Python: the real worker process, with a made-up picamera2."""
from __future__ import annotations

import sys
import textwrap
import threading
import time

import pytest

pytest.importorskip("cv2")

from modules.camera.services import capture as capture_mod  # noqa: E402
from modules.camera.services.bridge_worker import HEADER, NOT_INSTALLED, PICTURE  # noqa: E402
from modules.camera.services.capture import CameraCapture, FramePublisher  # noqa: E402
from modules.camera.services.capture_bridge import CameraBridge  # noqa: E402
from modules.camera.services.from_config import capture_config, imx500_config  # noqa: E402
from modules.camera.services.imx500_runner import Imx500Runner  # noqa: E402
from modules.camera.services.onsensor_bus import OnSensorEventBus  # noqa: E402

PICAMERA2 = """
import os, time
import numpy as np
print("libcamera greets on stdout")   # must not end up between the pictures

class Request:
    def make_array(self, _name): return np.full((48, 64, 3), (0, 0, 255), np.uint8)
    def get_metadata(self): return {"tensor": True}
    def release(self): pass

class Picamera2:
    def __init__(self, number=0): self.number, self.taken = number, 0
    def create_video_configuration(self, **kwargs): return kwargs
    def configure(self, configuration): self.camera_config = configuration
    def start(self): pass
    def close(self): pass
    def capture_request(self):
        time.sleep(0.01)
        self.taken += 1
        if self.taken > int(os.environ.get("DIES_AFTER", "1000000")): raise RuntimeError("cable loose")
        if self.taken > int(os.environ.get("SILENT_AFTER", "1000000")): time.sleep(60)
        return Request()
"""
IMX500 = """
from types import SimpleNamespace

class IMX500:
    camera_num = 1
    def __init__(self, model): self.network_intrinsics = SimpleNamespace(task="object detection", labels=["person", "cup"])
    def get_outputs(self, metadata, add_batch): return [[[[0.1, 0.2, 0.5, 0.6]]], [[0.9]], [[1]]] if metadata else None
"""
NETWORK = "class NetworkIntrinsics: pass\ndef postprocess_nanodet_detection(**_): return None\n"


@pytest.fixture
def pi(tmp_path, monkeypatch):
    """This Python plays the system's own: it finds picamera2."""
    def install(ai_camera=True, **environment):
        devices = tmp_path / "picamera2" / "devices"
        (devices / "imx500").mkdir(parents=True)
        (tmp_path / "picamera2" / "__init__.py").write_text(textwrap.dedent(PICAMERA2), encoding="utf-8")
        (devices / "__init__.py").write_text(IMX500 if ai_camera else "", encoding="utf-8")
        (devices / "imx500" / "__init__.py").write_text(NETWORK, encoding="utf-8")
        monkeypatch.setenv("PYTHONPATH", str(tmp_path))
        for name, value in environment.items():
            monkeypatch.setenv(name, str(value))
        monkeypatch.setattr(capture_mod, "system_python_with", lambda *_: sys.executable)
        monkeypatch.setattr(capture_mod, "Picamera2", None)
        monkeypatch.setattr(capture_mod, "assert_raspberry_pi", lambda: None)
    return install


@pytest.fixture
def robot():
    running = []

    def start(**settings):
        cfg = {"resolution": {"width": 64, "height": 48}, "bridge": {"restart_waits_s": [0.05], "silence_s": 0.6}, **settings}
        runner = Imx500Runner(imx500_config(cfg), bus=OnSensorEventBus())
        camera = CameraCapture(capture_config(cfg, runner.cfg), FramePublisher())
        running.append(camera)
        assert camera.start()
        runner.attach_camera(camera.picam, camera)
        assert runner.start()
        return camera, runner

    yield start
    for camera in running:
        camera.stop()


def _until(happened, seconds=20.0):
    ends = time.monotonic() + seconds
    while not happened():
        assert time.monotonic() < ends, "did not happen"
        time.sleep(0.02)


def test_pictures_and_what_the_ai_camera_saw_arrive(pi, robot):
    pi()
    camera, runner = robot()
    _until(lambda: camera.sees and runner.bus.latest() is not None)
    assert camera.pub.get_jpeg().startswith(b"\xff\xd8")
    seen = runner.bus.latest()
    assert [d.label for d in seen.detections] == ["cup"] and (seen.width, seen.height) == (64, 48)
    assert seen.detections[0].bbox_xyxy_norm == pytest.approx((0.2, 0.1, 0.6, 0.5))
    assert runner.available and runner.status()["reason"] == "running"
    assert camera.status()["backend"] == "picamera2_bridge"


def test_an_ordinary_camera_still_sends_pictures(pi, robot):
    pi(ai_camera=False)
    camera, runner = robot()
    _until(lambda: camera.sees)
    assert runner.bus.latest() is None and not runner.available
    assert runner.status()["reason"] == "not_an_ai_camera"


@pytest.mark.parametrize("trouble", ["DIES_AFTER", "SILENT_AFTER"])
def test_a_dead_or_silent_camera_is_started_again(pi, robot, trouble):
    pi(**{trouble: 3})
    camera, _runner = robot()
    _until(lambda: camera.status()["bridge_restarts"] >= 2, 40)
    assert camera.running and camera.pub.status()["frame_count"] >= 6


def test_ending_does_not_wait_for_the_next_picture(pi, robot):
    pi(SILENT_AFTER=3)
    camera, _runner = robot(bridge={"silence_s": 60})
    _until(lambda: camera.pub.status()["frame_count"] >= 3)
    started = time.monotonic()
    camera.stop()
    assert time.monotonic() - started < 2.5 and not camera.running and not camera.bridged


def test_missing_packages_are_not_tried_again(tmp_path, monkeypatch):
    broken = tmp_path / "cv2.py"
    broken.write_text("raise ImportError('no cv2 here')", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    bridge = CameraBridge(sys.executable, {}, lambda _: None, lambda _: None, restart_waits_s=[0.01])
    bridge.run(threading.Event())
    assert bridge.restarts == 0 and "no cv2 here" in bridge.error and NOT_INSTALLED == 3


def test_a_broken_stream_ends_without_filling_the_memory():
    import io

    bridge = CameraBridge("python3", {}, lambda _: pytest.fail("no picture"), lambda _: None)
    bridge._receive(io.BytesIO(HEADER.pack(PICTURE, 0x7FFFFFFF) + b"garbage"), threading.Event())
    assert "invalid message size" in bridge.error


def test_a_camera_that_stands_still_hands_out_nothing():
    import asyncio

    camera = CameraCapture(capture_config({"frozen_after_s": 0.05}, imx500_config({})), FramePublisher())
    camera._thread = threading.Thread(target=time.sleep, args=(1.0,), daemon=True)
    camera._thread.start()
    camera.pub.set_jpeg(b"\xff\xd8old")
    assert camera.sees and asyncio.run(camera.snapshot())
    time.sleep(0.1)
    assert not camera.sees and asyncio.run(camera.snapshot()) is None
