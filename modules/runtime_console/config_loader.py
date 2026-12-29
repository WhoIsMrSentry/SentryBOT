from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any, Mapping

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover - yaml is optional in fallback-only tests
    yaml = None

from modules.common.config_loader import deep_merge

DEFAULT_HIDDEN_PATHS: tuple[str, ...] = (
    "/camera/healthz",
    "/vlm/context/latest",
    "/vlm/results/latest",
    "/telemetry/metrics",
    "/speech/last",
    "/speech/direction",
    "/arduino/healthz",
    "/state/set/emotions",
    "/interactions/event",
    "/interactions/effect",
    "/neopixel/animate",
    "/neopixel/paint",
    "/neopixel/frame",
    "/oled_faces/manual",
    "/oled_faces/order",
    "/oled_faces/frame",
    "/console",
    "/runtime_console/snapshot",
    "/runtime_console/stream",
    "/runtime_console/stage",
    "/runtime_console/page",
)

_DEFAULT_CONFIG: dict[str, Any] = {
    "mode": "dashboard",
    "colors": True,
    "max_message_width": 120,
    "stage": {
        "hz": 10, "slow_every_s": 1.0, "drive": {"speed": 600, "turn": 400, "ttl_ms": 500},
        "moments": {"keep": 400, "look_every_s": 0.25},
    },
    "tui": {
        "hz": 8, "rows": 150, "camera_every_s": 1.0, "pan_step": 15, "tilt_step": 10,
        "stop_seen_after_s": 2.0, "rearm_after_s": 2.0, "quit_again_s": 3.0, "closes_within_s": 15.0,
    },
    "hidden_paths": list(DEFAULT_HIDDEN_PATHS),
}


def _env_bool(name: str, current: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return current
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_yaml_with_defaults(
    defaults: Mapping[str, Any],
    candidates: list[Path],
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Load the first existing YAML candidate and deep-merge with defaults and overrides."""
    cfg = copy.deepcopy(dict(defaults))
    for target_path in candidates:
        if target_path.exists():
            if yaml is None:
                break
            try:
                with target_path.open("r", encoding="utf-8") as fh:
                    data = yaml.safe_load(fh) or {}
                if isinstance(data, Mapping):
                    cfg = deep_merge(cfg, dict(data))
            except Exception:
                cfg = copy.deepcopy(dict(defaults))
            break
    if overrides and isinstance(overrides, Mapping):
        clean_overrides = {k: v for k, v in overrides.items() if v is not None}
        cfg = deep_merge(cfg, clean_overrides)
    return cfg


def load_config(
    config_path: str | os.PathLike | Mapping[str, Any] | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(config_path, Mapping) and overrides is None:
        overrides = config_path
        config_path = None

    default_path = Path(__file__).resolve().parent / "config" / "config.yml"
    candidates = [Path(config_path)] if config_path else [default_path]
    cfg = load_yaml_with_defaults(_DEFAULT_CONFIG, candidates, overrides=overrides)

    mode = os.getenv("SENTRYBOT_CONSOLE_MODE")
    if mode:
        cfg["mode"] = mode.strip().lower()
    cfg["colors"] = _env_bool("SENTRYBOT_CONSOLE_COLORS", bool(cfg.get("colors", True)))
    return cfg
