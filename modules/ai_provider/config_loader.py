"""Settings of ``modules/ai_provider``: its own file, and over it what ``load_ai_provider_config`` makes of agent.yaml."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import yaml

from modules.common.config_loader import (  # noqa: F401
    _normalize_base_url,
    _pick_model,
    _to_float,
    deep_merge,
    load_ai_provider_config,
)

_OWN_FILE = Path(__file__).parent / "config" / "config.yml"


def load_config(config_path: str | None = None) -> Dict[str, Any]:
    return deep_merge(yaml.safe_load(_OWN_FILE.read_text(encoding="utf-8")), load_ai_provider_config(config_path))
