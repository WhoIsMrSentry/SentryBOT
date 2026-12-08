from __future__ import annotations

import io
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from PIL import Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from remote_image.comfy_client import ComfyUIClient  # noqa: E402
from remote_image.config import RuntimeConfig  # noqa: E402
from remote_image.engine import RemoteImageEngine  # noqa: E402
from remote_image.gpu_coordinator import GpuCoordinator  # noqa: E402
from remote_image.server import create_app  # noqa: E402
from remote_image.workflow import (  # noqa: E402
    build_minimax_h3_api_workflow,
    infer_aspect_ratio,
    normalize_aspect_ratio,
)


def _png_bytes(width: int = 256, height: int = 144, color: tuple[int, int, int] = (20, 120, 220)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def test_minimax_h3_workflow_builder_and_aspect_ratio_aliases() -> None:
    assert normalize_aspect_ratio("16:9") == "16:9 (Widescreen)"
    assert normalize_aspect_ratio("3:4") == "3:4 (Portrait Standard)"
    assert infer_aspect_ratio(None, 800, 480) == "16:9 (Widescreen)"
    assert infer_aspect_ratio(None, 480, 480) == "1:1 (Square)"

    cfg = RuntimeConfig()
    graph, seed = build_minimax_h3_api_workflow(
        cfg,
        prompt_text="Detailed obsidian observatory at twilight",
        aspect_ratio="16:9 (Widescreen)",
        megapixels=4.0,
        seed=4242,
        steps=6,
    )
    assert seed == 4242
    assert graph["1"]["class_type"] == "UNETLoader"
    assert graph["2"]["inputs"]["type"] == "minimax"
    assert graph["24"]["class_type"] == "ResolutionSelector"
    assert graph["24"]["inputs"]["aspect_ratio"] == "16:9 (Widescreen)"
    assert graph["24"]["inputs"]["megapixels"] == 4.0
    assert graph["30"]["class_type"] == "MiniMaxH3ImageConditioning"
    assert graph["30"]["inputs"]["prompt"] == "Detailed obsidian observatory at twilight"
    assert graph["35"]["inputs"]["noise_seed"] == 4242
    assert graph["37"]["inputs"]["steps"] == 6
    assert graph["38"]["class_type"] == "SamplerLCM"
    assert graph["33"]["class_type"] == "VAEDecodeTiled"
    assert graph["34"]["class_type"] == "SaveImage"


def test_auth_401_and_healthz_reports_vram_comfy_and_ollama(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(
            is_available=lambda: True,
            mem_get_info=lambda: (6 * 1024**3, 8 * 1024**3),
        )
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    cfg = RuntimeConfig(auth_token="secret-img-token", output_cache_dir=str(tmp_path / "out"))
    comfy = ComfyUIClient(cfg)
    gpu = GpuCoordinator(cfg)
    monkeypatch.setattr(comfy, "health", lambda: {"reachable": True, "url": cfg.comfy_url})
    monkeypatch.setattr(gpu, "ollama_health", lambda: {"configured": True, "reachable": True, "loaded_models": ["sentry:latest"]})

    engine = RemoteImageEngine(cfg, comfy_client=comfy, gpu_coordinator=gpu)
    app = create_app(cfg, engine=engine)
    with TestClient(app) as client:
        health = client.get("/healthz")
        assert health.status_code == 200
        hdata = health.json()
        assert hdata["ready"] is True
        assert hdata["vram"]["total_mb"] == 8192.0
        assert hdata["ollama"]["loaded_models"] == ["sentry:latest"]

        assert client.post("/image/generate", json={"prompt": "robot"}).status_code == 401
        assert (
            client.post(
                "/image/generate",
                headers={"X-Auth-Token": "wrong"},
                json={"prompt": "robot"},
            ).status_code
            == 401
        )
        assert (
            client.get(
                "/image/jobs",
                headers={"Authorization": "Bearer secret-img-token"},
            ).status_code
            == 200
        )


def test_gpu_handoff_expand_unload_generate_free_and_resize(tmp_path: Path) -> None:
    events: list[str] = []
    submitted_prompts: list[dict] = []
    raw_png = _png_bytes(256, 144)

    cfg = RuntimeConfig(
        auth_token="tok",
        comfy_poll_interval_s=0.05,
        enhance_prompt=True,
        unload_ollama_before_gen=True,
        free_comfy_after_gen=True,
        output_cache_dir=str(tmp_path / "cache"),
    )
    comfy = ComfyUIClient(cfg)
    gpu = GpuCoordinator(cfg)

    def _mock_ollama_get(url: str, **_kwargs):
        if url.endswith("/api/ps"):
            return SimpleNamespace(status_code=200, content=b"{}", json=lambda: {"models": [{"name": "sentry:latest"}]})
        return SimpleNamespace(status_code=404, content=b"{}", json=lambda: {})

    def _mock_ollama_post(url: str, json=None, **_kwargs):
        if url.endswith("/api/chat"):
            events.append("expand_prompt")
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"message": {"content": "A cinematic cyberpunk lighthouse in rain, dramatic neon reflections."}},
            )
        if url.endswith("/api/generate"):
            assert json["keep_alive"] == 0
            events.append(f"unload:{json['model']}")
            return SimpleNamespace(status_code=200, json=lambda: {"done": True})
        return SimpleNamespace(status_code=404, json=lambda: {})

    gpu._session.get = MagicMock(side_effect=_mock_ollama_get)
    gpu._session.post = MagicMock(side_effect=_mock_ollama_post)

    def _mock_comfy_post(url: str, json=None, **_kwargs):
        if url.endswith("/prompt"):
            events.append("comfy_prompt")
            submitted_prompts.append(json["prompt"])
            return SimpleNamespace(status_code=200, text="{}", json=lambda: {"prompt_id": json["prompt_id"], "node_errors": {}})
        if url.endswith("/free"):
            events.append("comfy_free")
            return SimpleNamespace(status_code=200, text="{}", json=lambda: {})
        return SimpleNamespace(status_code=200, text="{}", json=lambda: {})

    def _mock_comfy_get(url: str, **_kwargs):
        if "/history/" in url:
            pid = url.rsplit("/", 1)[-1]
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    pid: {
                        "status": {"completed": True, "status_str": "success"},
                        "outputs": {"34": {"images": [{"filename": "h3_0001.png", "subfolder": "sentrybot", "type": "output"}]}},
                    }
                },
            )
        if "/view?" in url:
            events.append("comfy_download")
            return SimpleNamespace(status_code=200, content=raw_png, raise_for_status=lambda: None)
        return SimpleNamespace(status_code=200, json=lambda: {})

    comfy._session.post = MagicMock(side_effect=_mock_comfy_post)
    comfy._session.get = MagicMock(side_effect=_mock_comfy_get)

    engine = RemoteImageEngine(cfg, comfy_client=comfy, gpu_coordinator=gpu)
    app = create_app(cfg, engine=engine)
    headers = {"X-Auth-Token": "tok"}

    with TestClient(app) as client:
        res = client.post(
            "/image/generate",
            headers=headers,
            json={"prompt": "yağmurlu deniz feneri", "aspect_ratio": "16:9", "wait": True},
        )
        assert res.status_code == 200
        job = res.json()
        assert job["status"] == "ready"
        assert job["width"] == 256
        assert job["height"] == 144
        assert "cyberpunk lighthouse" in job["prompt_used"]
        assert submitted_prompts[0]["30"]["inputs"]["prompt"] == job["prompt_used"]
        assert events == ["expand_prompt", "unload:sentry:latest", "comfy_prompt", "comfy_download", "comfy_free"]

        # Original PNG
        img_orig = client.get(f"/image/jobs/{job['job_id']}/image", headers=headers)
        assert img_orig.status_code == 200
        assert img_orig.headers["content-type"] == "image/png"
        assert img_orig.headers["X-Image-Width"] == "256"

        # Scaled JPEG for a target small screen
        img_scaled = client.get(
            f"/image/jobs/{job['job_id']}/image?max_width=128&max_height=72&format=jpeg",
            headers=headers,
        )
        assert img_scaled.status_code == 200
        assert img_scaled.headers["content-type"] == "image/jpeg"
        assert img_scaled.headers["X-Image-Width"] == "128"
        assert img_scaled.headers["X-Image-Height"] == "72"
