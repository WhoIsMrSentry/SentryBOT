from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from modules.common.config_loader import _deep_update

_DEFAULT_CFG_PATH = Path(__file__).parent / "config" / "config.yml"


def _parse_bool(raw: str) -> bool:
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def load_config(path: str | os.PathLike[str] | None = None, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Load YAML config for the display module with env and optional dict overrides."""
    cfg_path = Path(path) if path else Path(os.getenv("DISPLAY_CONFIG", _DEFAULT_CFG_PATH))
    if not cfg_path.exists():
        cfg_path = _DEFAULT_CFG_PATH
    with open(cfg_path, "r", encoding="utf-8") as fh:
        data: Dict[str, Any] = yaml.safe_load(fh) or {}

    env: Dict[str, Any] = {}
    if os.getenv("DISPLAY_HOST"):
        env.setdefault("server", {})["host"] = str(os.getenv("DISPLAY_HOST")).strip()
    if os.getenv("DISPLAY_PORT"):
        env.setdefault("server", {})["port"] = int(os.getenv("DISPLAY_PORT", "8104"))
    if os.getenv("DISPLAY_STORAGE_DIR"):
        env["storage_dir"] = str(os.getenv("DISPLAY_STORAGE_DIR")).strip()
    if os.getenv("DISPLAY_SCREEN_BACKEND"):
        env.setdefault("screen", {})["backend"] = str(os.getenv("DISPLAY_SCREEN_BACKEND")).strip().lower()
    if os.getenv("DISPLAY_SCREEN_WIDTH"):
        env.setdefault("screen", {})["width"] = int(os.getenv("DISPLAY_SCREEN_WIDTH", "0"))
    if os.getenv("DISPLAY_SCREEN_HEIGHT"):
        env.setdefault("screen", {})["height"] = int(os.getenv("DISPLAY_SCREEN_HEIGHT", "0"))

    if os.getenv("SENTRYBOT_IMAGE_GEN_ENABLED") is not None:
        env.setdefault("remote_image_gen", {})["enabled"] = _parse_bool(os.getenv("SENTRYBOT_IMAGE_GEN_ENABLED", "false"))
    if os.getenv("SENTRYBOT_IMAGE_GEN_ENDPOINT"):
        env.setdefault("remote_image_gen", {})["endpoint"] = str(os.getenv("SENTRYBOT_IMAGE_GEN_ENDPOINT")).strip()
    if os.getenv("SENTRYBOT_IMAGE_GEN_AUTH_TOKEN"):
        env.setdefault("remote_image_gen", {})["auth_token"] = str(os.getenv("SENTRYBOT_IMAGE_GEN_AUTH_TOKEN")).strip()

    merged = _deep_update(data, env)
    if overrides:
        merged = _deep_update(merged, overrides)
    return merged
