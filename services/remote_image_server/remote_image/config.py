from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from pydantic import BaseModel


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _int_env(name: str, default: int, *, minimum: Optional[int] = None) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        val = default
    else:
        val = int(raw)
    if minimum is not None:
        val = max(minimum, val)
    return val


def _float_env(name: str, default: float, *, minimum: Optional[float] = None) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        val = default
    else:
        val = float(raw)
    if minimum is not None:
        val = max(minimum, val)
    return val


def _load_dotenv_once() -> None:
    candidates = [Path.cwd() / ".env"]
    try:
        candidates.append(Path(__file__).resolve().parents[3] / ".env")
    except Exception:
        pass
    for target in candidates:
        if not target.exists():
            continue
        for raw in target.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key and key not in os.environ:
                os.environ[key] = value.strip().strip('"').strip("'")


def default_ollama_base_url() -> str:
    raw = (
        os.getenv("IMG_OLLAMA_URL")
        or os.getenv("SENTRYBOT_OLLAMA_BASE_URL")
        or os.getenv("OLLAMA_BASE_URL")
        or os.getenv("OLLAMA_HOST")
        or "http://127.0.0.1:11434"
    )
    value = str(raw).strip().rstrip("/")
    for suffix in ("/api/chat", "/api/generate", "/api/tags"):
        if value.endswith(suffix):
            value = value[: -len(suffix)]
    return value or "http://127.0.0.1:11434"


class RuntimeConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8092
    auth_token: str = ""
    comfy_url: str = "http://127.0.0.1:8188"
    comfy_timeout_s: float = 15.0
    comfy_poll_interval_s: float = 0.8
    comfy_job_timeout_s: float = 300.0
    comfy_workflow_path: str = ""
    comfy_unet_name: str = "minimax_h3_image_pruned_int8_convrot.safetensors"
    comfy_clip_name: str = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
    comfy_vae_name: str = "minimax_h3_image_vae_fp16.safetensors"
    default_aspect_ratio: str = "16:9 (Widescreen)"
    default_megapixels: float = 4.0
    default_steps: int = 6
    default_cfg: float = 1.0
    default_tile_size: int = 512
    default_filename_prefix: str = "sentrybot/h3"
    ollama_base_url: str = "http://127.0.0.1:11434"
    enhance_prompt: bool = True
    enhance_model: str = "nemotron-3.5-bolt:e4b"
    enhance_timeout_s: float = 30.0
    unload_ollama_before_gen: bool = True
    free_comfy_after_gen: bool = True
    max_jobs_history: int = 32
    output_cache_dir: str = ""


def load_runtime_config() -> RuntimeConfig:
    _load_dotenv_once()
    base_dir = Path(__file__).resolve().parent.parent
    auth_token = (
        os.getenv("IMG_AUTH_TOKEN")
        or os.getenv("SENTRYBOT_IMAGE_GEN_AUTH_TOKEN")
        or ""
    ).strip()
    cache_dir = str(os.getenv("IMG_OUTPUT_CACHE_DIR", str(base_dir / "runtime_outputs"))).strip()
    return RuntimeConfig(
        host=str(os.getenv("IMG_HOST", os.getenv("SENTRYBOT_IMAGE_HOST", "127.0.0.1"))).strip() or "127.0.0.1",
        port=_int_env("IMG_PORT", 8092, minimum=1),
        auth_token=auth_token,
        comfy_url=str(os.getenv("COMFY_URL", "http://127.0.0.1:8188")).strip().rstrip("/") or "http://127.0.0.1:8188",
        comfy_timeout_s=_float_env("COMFY_TIMEOUT_S", 15.0, minimum=1.0),
        comfy_poll_interval_s=_float_env("COMFY_POLL_INTERVAL_S", 0.8, minimum=0.1),
        comfy_job_timeout_s=_float_env("COMFY_JOB_TIMEOUT_S", 300.0, minimum=10.0),
        comfy_workflow_path=str(os.getenv("COMFY_WORKFLOW_PATH", "")).strip(),
        comfy_unet_name=str(os.getenv("COMFY_UNET_NAME", "minimax_h3_image_pruned_int8_convrot.safetensors")).strip(),
        comfy_clip_name=str(os.getenv("COMFY_CLIP_NAME", "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors")).strip(),
        comfy_vae_name=str(os.getenv("COMFY_VAE_NAME", "minimax_h3_image_vae_fp16.safetensors")).strip(),
        default_aspect_ratio=str(os.getenv("IMG_DEFAULT_ASPECT_RATIO", "16:9 (Widescreen)")).strip(),
        default_megapixels=_float_env("IMG_DEFAULT_MEGAPIXELS", 4.0, minimum=0.1),
        default_steps=_int_env("IMG_STEPS", 6, minimum=1),
        default_cfg=_float_env("IMG_CFG", 1.0, minimum=0.0),
        default_tile_size=_int_env("IMG_VAE_TILE_SIZE", 512, minimum=128),
        default_filename_prefix=str(os.getenv("IMG_FILENAME_PREFIX", "sentrybot/h3")).strip() or "sentrybot/h3",
        ollama_base_url=default_ollama_base_url(),
        enhance_prompt=_bool_env("IMG_ENHANCE_PROMPT", True),
        enhance_model=str(os.getenv("IMG_ENHANCE_MODEL", "nemotron-3.5-bolt:e4b")).strip(),
        enhance_timeout_s=_float_env("IMG_ENHANCE_TIMEOUT_S", 30.0, minimum=2.0),
        unload_ollama_before_gen=_bool_env("IMG_UNLOAD_OLLAMA", True),
        free_comfy_after_gen=_bool_env("IMG_FREE_COMFY_AFTER", True),
        max_jobs_history=_int_env("IMG_MAX_JOBS_HISTORY", 32, minimum=4),
        output_cache_dir=cache_dir,
    )
