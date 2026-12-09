from __future__ import annotations

import base64
import io
from pathlib import Path
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from modules.visual_output.display import DisplayService
from modules.visual_output.display.api.router import get_router
from modules.visual_output.display.config_loader import load_config
from modules.visual_output.display.services.sink import VirtualDisplaySink


def _png_bytes(width: int = 320, height: int = 180, color: tuple[int, int, int] = (40, 180, 120)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def test_import_and_config_loader(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SENTRYBOT_IMAGE_GEN_ENABLED", "true")
    monkeypatch.setenv("SENTRYBOT_IMAGE_GEN_ENDPOINT", "http://10.0.0.5:8092")
    monkeypatch.setenv("DISPLAY_SCREEN_WIDTH", "800")
    monkeypatch.setenv("DISPLAY_SCREEN_HEIGHT", "480")
    monkeypatch.setenv("DISPLAY_STORAGE_DIR", str(tmp_path / "disp"))

    cfg = load_config()
    assert cfg["remote_image_gen"]["enabled"] is True
    assert cfg["remote_image_gen"]["endpoint"] == "http://10.0.0.5:8092"
    assert cfg["screen"]["width"] == 800
    assert cfg["screen"]["height"] == 480


def test_virtual_sink_show_fit_lru_prune_and_clear(tmp_path: Path) -> None:
    sink = VirtualDisplaySink(
        {
            "storage_dir": str(tmp_path / "gallery"),
            "max_stored_images": 2,
            "screen": {"backend": "virtual", "width": 160, "height": 90, "fit_mode": "contain", "image_format": "png"},
        }
    )
    f1 = sink.show(_png_bytes(320, 180, (10, 20, 30)), prompt="one")
    assert f1.width == 160
    assert f1.height == 90
    sink.show(_png_bytes(320, 180, (20, 30, 40)), prompt="two")
    f3 = sink.show(_png_bytes(320, 180, (30, 40, 50)), prompt="three")

    gallery = sink.list_gallery(limit=10)
    assert len(gallery) <= 2
    assert sink.current_frame() is not None
    assert sink.current_frame().image_id == f3.image_id

    # Reload from disk preserves current frame
    reloaded = VirtualDisplaySink({"storage_dir": str(tmp_path / "gallery")})
    assert reloaded.current_frame() is not None
    assert reloaded.current_frame().image_id == f3.image_id

    reloaded.clear()
    assert reloaded.current_frame() is None
    assert reloaded.current_bytes() is None


def test_display_router_and_async_generation_flow(tmp_path: Path) -> None:
    raw = _png_bytes(256, 144)
    remote = MagicMock()
    remote.enabled = True
    remote.endpoint = "http://mock-pc:8092"
    remote.poll_interval_s = 0.02
    remote.max_wait_s = 10.0
    remote.health.return_value = {"enabled": True, "reachable": True}
    remote.submit_generate.return_value = {"job_id": "pc-job-1", "status": "queued"}
    remote.get_job.return_value = {
        "job_id": "pc-job-1",
        "status": "ready",
        "progress": 1.0,
        "seed": 99,
        "aspect_ratio": "16:9 (Widescreen)",
        "prompt_used": "A glowing nocturnal owl on a cyberpunk rooftop",
        "duration_s": 55.2,
    }
    remote.download_image.return_value = (raw, "image/png")

    ready_calls: list[str] = []
    svc = DisplayService(
        {
            "enabled": True,
            "storage_dir": str(tmp_path / "disp"),
            "screen": {"backend": "virtual", "width": 0, "height": 0, "image_format": "png"},
            "remote_image_gen": {"enabled": True, "endpoint": "http://mock-pc:8092", "speak_on_ready": True},
        },
        remote_client=remote,
        on_image_ready=lambda frame, _job: ready_calls.append(frame.image_id),
    )

    app = FastAPI()
    app.include_router(get_router(svc))
    with TestClient(app) as client:
        gen = client.post("/display/generate", json={"prompt": "gece baykuşu", "wait": True})
        assert gen.status_code == 200
        job = gen.json()["job"]
        assert job["status"] == "ready"
        assert job["width"] == 256
        assert job["height"] == 144
        assert len(ready_calls) == 1

        cur = client.get("/display/current")
        assert cur.status_code == 200
        assert cur.json()["has_current"] is True
        assert cur.json()["current"]["source"] == "comfyui"

        img = client.get("/display/current/image")
        assert img.status_code == 200
        assert img.headers["content-type"].startswith("image/png")

        preview = client.get("/display/preview")
        assert preview.status_code == 200
        assert "/display/current/image" in preview.text

        # Manual base64 show + clear
        b64 = base64.b64encode(_png_bytes(64, 64)).decode("ascii")
        shown = client.post("/display/show", json={"image_b64": b64, "prompt": "manual test"})
        assert shown.status_code == 200
        assert shown.json()["current"]["width"] == 64

        cleared = client.post("/display/clear")
        assert cleared.status_code == 200
        assert client.get("/display/current/image").status_code == 404


def test_gateway_bootstrap_mounts_display(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.gateway.services.bootstrap import bootstrap

    monkeypatch.setenv("DISPLAY_STORAGE_DIR", str(tmp_path / "gw_disp"))
    app = FastAPI()
    started = bootstrap(app, {"include": {"display": True, "state_manager": True}})
    assert "display" in started

    client = TestClient(app)
    resp = client.get("/display/status")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
