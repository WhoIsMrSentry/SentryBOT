"""Tests for headless SSD1306 buffer capture and /oled_faces/frame endpoint."""
from __future__ import annotations

import base64

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

pytest.importorskip("PIL")
from PIL import Image

from modules.visual_output.oled_faces.api.router import get_router
from modules.visual_output.oled_faces.config_loader import load_config
from modules.visual_output.oled_faces.services.pi_ssd1306_driver import PiSsd1306Driver
from modules.visual_output.oled_faces.xOledFacesService import xOledFacesService


def test_driver_captures_frame_bytes_even_when_i2c_disabled():
    drv = PiSsd1306Driver({"enabled": False})
    img = Image.new("1", (128, 64), 0)
    px = img.load()
    px[5, 3] = 1

    drv.show_pil_image(img)
    raw = drv.frame_bytes()
    assert len(raw) == 1024
    # SSD1306 page 0 (y=0..7), column x=5, bit 3 (1 << 3 = 8)
    assert (raw[5] & (1 << 3)) != 0


def test_oled_service_frame_snapshot_and_http_route():
    cfg = load_config(overrides={"display": {"enabled": False}})
    svc = xOledFacesService(cfg=cfg)
    img = Image.new("1", (128, 64), 0)
    img.putpixel((20, 10), 1)
    svc.display._driver.show_pil_image(img)

    snap = svc.frame_snapshot(include_pixels=True)
    assert snap["ok"] is True
    assert snap["width"] == 128
    assert snap["height"] == 64
    decoded = base64.b64decode(snap["frame_b64"])
    assert len(decoded) == 1024
    # y=10 -> page 1 (offset 128), x=20 -> idx 148, bit 2 (10 & 7 = 2 -> 1 << 2 = 4)
    assert (decoded[128 + 20] & (1 << 2)) != 0

    app = FastAPI()
    app.include_router(get_router(svc))
    client = TestClient(app)

    r_full = client.get("/oled_faces/frame")
    assert r_full.status_code == 200
    assert r_full.json()["frame_b64"] == snap["frame_b64"]

    r_meta = client.get("/oled_faces/frame?pixels=false")
    assert r_meta.status_code == 200
    assert r_meta.json()["frame_b64"] == ""


def test_virtual_oled_engine_renders_live_frames_without_i2c():
    import time
    from modules.visual_output.oled_faces.services.legacy_map import FaceCommand, resolve_animation

    assert resolve_animation("happy") == FaceCommand(mood="happy", activity="idle")

    cfg = load_config(overrides={"display": {"enabled": True, "bus": 99}})
    svc = xOledFacesService(cfg=cfg)
    svc.start()
    try:
        # Honest hardware state remains False when I2C is absent
        assert svc.status()["has_display"] is False
        assert svc.display._engine is not None
        assert svc.apply_manual("bitmap", "happy")["ok"] is True

        deadline = time.monotonic() + 2.5
        snap = {}
        while time.monotonic() < deadline:
            snap = svc.frame_snapshot(include_pixels=True)
            if snap.get("frame_b64") and snap.get("mood") == "happy":
                break
            time.sleep(0.05)

        assert snap["mood"] == "happy"
        assert len(base64.b64decode(snap["frame_b64"])) == 1024
    finally:
        svc.stop()
