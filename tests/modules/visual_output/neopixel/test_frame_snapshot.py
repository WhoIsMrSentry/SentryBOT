"""Tests for NeoDriver/NeoRunner live 23-LED RGB snapshots and /neopixel/frame."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.visual_output.neopixel.api.router import get_router
from modules.visual_output.neopixel.services.driver import NeoDriverConfig
from modules.visual_output.neopixel.services.runner import NeoRunner


def test_neopixel_frame_snapshot_and_router():
    segments = [
        {"name": "jewel", "start": 0, "count": 7},
        {"name": "stick", "start": 7, "count": 16},
    ]
    runner = NeoRunner(
        NeoDriverConfig(num_leds=23, backend="sim", max_brightness=1.0, max_current_ma=0),
        segments=segments,
    )
    try:
        assert runner.fill_segment("jewel", 12, 34, 56) is True
        snap = runner.frame_snapshot()
        assert snap["num_leds"] == 23
        assert len(snap["leds"]) == 23
        assert snap["leds"][0] == [12, 34, 56]
        assert snap["leds"][6] == [12, 34, 56]
        assert snap["leds"][7] == [0, 0, 0]

        app = FastAPI()
        app.include_router(get_router(runner))
        client = TestClient(app)

        resp = client.get("/neopixel/frame")
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["num_leds"] == 23
        assert body["leds"][0] == [12, 34, 56]
        assert "segments" in body
        assert "animation_generation" in body

        # Without force=True, active companion mode keeps blocking manual fill; force=True clears companion
        if runner._companion is None:
            from modules.visual_output.neopixel.services.companion_leds import CompanionLedController

            runner._companion = CompanionLedController(runner.driver, {"enabled": True}, frame_lock=runner._frame_lock)
        assert client.post("/neopixel/companion/mode", json={"mode": "listen"}).json()["ok"] is True
        assert client.post("/neopixel/fill?r_=255&g=0&b=0").json()["ok"] is False
        forced = client.post("/neopixel/fill?r_=10&g=20&b=30&force=true")
        assert forced.status_code == 200
        assert forced.json()["ok"] is True
        assert runner.frame_snapshot()["leds"][0] == [10, 20, 30]
    finally:
        runner.stop()
