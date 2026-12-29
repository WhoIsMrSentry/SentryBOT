"""The webcam of a PC for a robot in WSL: a made-up ffmpeg.exe that speaks like the real one (measured 2026-12-27)."""
from __future__ import annotations

import io
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

cv2 = pytest.importorskip("cv2")
import numpy as np  # noqa: E402

from modules.camera.config_loader import load_config  # noqa: E402
from modules.camera.services import capture as capture_mod, windows_webcam  # noqa: E402
from modules.camera.services.capture import CameraCapture, FramePublisher  # noqa: E402
from modules.camera.services.from_config import capture_config, imx500_config  # noqa: E402
from modules.camera.services.windows_webcam import NO_FFMPEG, WindowsWebcam  # noqa: E402

LIST = b"""[in#0 @ 01] "HP Wide Vision HD Camera" (video)\r
[in#0 @ 01]   Alternative name "@device_pnp_x"\r
[in#0 @ 01] "OBS Virtual Camera" (none)\r
[in#0 @ 01] "EOS Webcam Utility Pro" (video)\r
[in#0 @ 01] "Mikrofon Dizisi" (audio)\r
Error opening input file dummy.\r
"""
FFMPEG = '''
import sys, time, pathlib
import cv2, numpy as np
here, asked = pathlib.Path(__file__).parent, sys.argv[1:]
with open(here / "asked.txt", "a", encoding="utf-8") as f: f.write(" ".join(asked) + "\\n")
trouble = (here / "trouble.txt").read_text() if (here / "trouble.txt").exists() else ""
if trouble == "busy":
    print("[in#0] Could not run graph (sometimes caused by a device already in use by other application)", file=sys.stderr)
    print("[in#0] Error opening input: I/O error\\nError opening input file video=x.", file=sys.stderr); sys.exit(1)
if trouble == "size" and "-video_size" in asked:
    print("[in#0] Could not set video options\\n[in#0] Error opening input: I/O error", file=sys.stderr); sys.exit(1)
picture = np.zeros((48, 64, 3), np.uint8); picture[:, :32] = (0, 0, 255)      # the left half is red
data = cv2.imencode(".jpg", picture)[1].tobytes()
while True:
    sys.stdout.buffer.write(b"--ffmpeg\\r\\nContent-type: image/jpeg\\r\\nContent-length: %d\\r\\n\\r\\n" % len(data) + data + b"\\r\\n")
    sys.stdout.buffer.flush(); time.sleep(0.01)
'''


def _windows_has(monkeypatch, listed):
    monkeypatch.setattr(windows_webcam, "subprocess", SimpleNamespace(run=lambda *_a, **_k: SimpleNamespace(stderr=listed), DEVNULL=None))


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """A WSL without /dev/video, beside a Windows with a webcam."""
    (tmp_path / "ffmpeg.py").write_text(FFMPEG, encoding="utf-8")
    start = subprocess.Popen
    made_up = [sys.executable, str(tmp_path / "ffmpeg.py")]
    _windows_has(monkeypatch, LIST)
    monkeypatch.setattr(subprocess, "Popen", lambda command, **k: start(
        [*made_up, *command[1:]] if command[0] == "ffmpeg.exe" else command, **k))
    monkeypatch.setattr(capture_mod, "is_wsl", lambda: True)
    monkeypatch.setattr(capture_mod, "windows_ffmpeg", lambda wanted: wanted)
    monkeypatch.setattr(capture_mod, "system_python_with", lambda *_: None)
    monkeypatch.setattr(capture_mod, "Picamera2", None)
    monkeypatch.setattr(CameraCapture, "_start_opencv", lambda *_: False)
    monkeypatch.setenv("SENTRYBOT_PROFILE", "pc-test")
    return tmp_path


@pytest.fixture
def camera():
    running = []

    def start(**settings):
        cfg = load_config(None, {"resolution": {"width": 64, "height": 48}, "bridge": {"restart_waits_s": [0.05]}, **settings})
        running.append(CameraCapture(capture_config(cfg, imx500_config(cfg)), FramePublisher()))
        assert running[0].start()
        return running[0]

    yield start
    for one in running:
        one.stop()


def _until(happened, seconds=20.0):
    ends = time.monotonic() + seconds
    while not happened():
        assert time.monotonic() < ends, "did not happen"
        time.sleep(0.02)


def test_the_robot_sees_through_the_webcam_of_windows(pc, camera):
    seen = camera()
    _until(lambda: seen.sees)
    state = seen.status()
    assert state["backend"] == "windows_webcam" and not state["picamera2_available"] and not state["last_error"]
    assert not seen.bridged, "no AI camera in it: the robot has to find people itself"
    assert seen.stands_still, "it does not turn with the head"
    asked = (pc / "asked.txt").read_text(encoding="utf-8")
    assert "video=HP Wide Vision HD Camera" in asked and "-video_size 64x48" in asked and "-c copy" in asked
    seen.stop()
    assert not seen.running and not seen.stands_still


def test_pictures_are_turned_as_the_settings_say_and_not_more_of_them_come_than_asked(pc, camera):
    seen = camera(flip="h", fps_target=10)
    _until(lambda: seen.sees)
    before = seen.pub.status()["frame_count"]
    time.sleep(1.0)
    assert 6 <= seen.pub.status()["frame_count"] - before <= 12
    turned = cv2.imdecode(np.frombuffer(seen.pub.get_jpeg(), np.uint8), cv2.IMREAD_COLOR)
    assert turned[24, 60, 2] > 200 > 60 > turned[24, 4, 2], "red is on the right now"


def test_a_busy_webcam_is_named_and_tried_again(pc, camera):
    (pc / "trouble.txt").write_text("busy")
    seen = camera()
    _until(lambda: "başka bir program" in seen.last_error)
    assert "HP Wide Vision HD Camera" in seen.last_error and not seen.sees
    (pc / "trouble.txt").unlink()
    _until(lambda: seen.sees)
    assert not seen.last_error


def test_a_webcam_without_the_wanted_size_gives_its_own(pc, camera):
    (pc / "trouble.txt").write_text("size")
    seen = camera(webcam={"name": "Kamera 2"})
    _until(lambda: seen.sees)
    first, second = (pc / "asked.txt").read_text(encoding="utf-8").splitlines()[:2]
    assert "-video_size" in first and "-video_size" not in second and "scale=64:-2" in second
    assert "video=Kamera 2" in second


def test_without_ffmpeg_it_says_what_is_missing(pc, camera, monkeypatch):
    monkeypatch.setattr(capture_mod, "windows_ffmpeg", lambda _wanted: None)
    cfg = load_config(None)
    blind = CameraCapture(capture_config(cfg, imx500_config(cfg)), FramePublisher())
    assert not blind.start() and blind.last_error == NO_FFMPEG


def test_on_a_pi_the_webcam_is_never_asked(monkeypatch):
    monkeypatch.setattr(capture_mod, "assert_raspberry_pi", lambda: None)
    monkeypatch.setattr(CameraCapture, "_start_picamera", lambda *_: False)
    monkeypatch.setattr(CameraCapture, "_start_bridge", lambda *_: True)
    for webcam in ("_start_opencv", "_start_windows_webcam"):
        monkeypatch.setattr(CameraCapture, webcam, lambda *_: pytest.fail("asked for a webcam"))
    cfg = load_config(None)
    assert cfg["backend"] == "auto" and CameraCapture(capture_config(cfg, imx500_config(cfg)), FramePublisher()).start()


def test_no_webcam_and_a_broken_stream(monkeypatch):
    _windows_has(monkeypatch, b"nothing here")
    webcam = WindowsWebcam("ffmpeg.exe", "", (64, 48), lambda _: pytest.fail("no picture"), restart_waits_s=[0.01])
    stop = threading.Event()
    thread = threading.Thread(target=webcam.run, args=(stop,), daemon=True)
    thread.start()
    _until(lambda: webcam.restarts >= 2 and "bulunamadı" in webcam.error)
    stop.set()
    thread.join(2.0)
    webcam._receive(io.BytesIO(b"--ffmpeg\r\nContent-length: 99999999\r\n\r\nxx"), threading.Event())
    assert "invalid picture size" in webcam.error
    webcam._receive(io.BytesIO(b"--ffmpeg\r\nContent-length: 10\r\n\r\nxx"), threading.Event())


def test_the_head_does_not_chase_what_a_standing_webcam_sees(monkeypatch):
    from fastapi import FastAPI

    from modules.gateway.services import bootstrap_ai

    monkeypatch.setattr(bootstrap_ai, "_should_autostart_services", lambda: False)
    for stands_still in (True, False):
        started = {"camera": SimpleNamespace(running=True, stands_still=stands_still)}
        bootstrap_ai._include_vlm_bridge(FastAPI(), started, {})
        assert started["vlm_bridge"]._follow_cfg["camera_on_head"] is not stands_still
