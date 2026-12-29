"""config.yml, with every value open to the environment."""
from __future__ import annotations

import ipaddress
import os
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import yaml

from modules.common.config_loader import is_placeholder_secret, load_dotenv

FILE = Path(__file__).with_name("config.yml")
SHORTEST_KEY = 24


def _from_environment(values: Dict[str, Any], env: Mapping[str, str], prefix: str) -> Dict[str, Any]:
    return {key: _from_environment(value, env, f"{prefix}_{key.upper()}") if isinstance(value, dict)
            else _value(env, f"{prefix}_{key.upper()}", value) for key, value in values.items()}


def _value(env: Mapping[str, str], name: str, usual: Any) -> Any:
    text = str(env.get(name) or "").strip()
    if not text:
        return usual
    if isinstance(usual, str):
        return text
    value = yaml.safe_load(text)
    if isinstance(usual, bool) != isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name}={text!r} does not fit; the usual value is {usual!r}")
    return type(usual)(value)


def load(env: Optional[Mapping[str, str]] = None, path: Path = FILE) -> Dict[str, Any]:
    if env is None:
        load_dotenv()
        env = os.environ
    settings = _from_environment(yaml.safe_load(path.read_text(encoding="utf-8")), env, "SENTRYBOT_SERVER")
    if is_placeholder_secret(settings["token"]):
        settings["token"] = ""
    return settings


def why_unsafe(settings: Mapping[str, Any]) -> str:
    """Why this server must not be started like this; empty when it may."""
    host = str(settings["host"])
    try:
        only_here = ipaddress.ip_address(host).is_loopback
    except ValueError:
        only_here = host == "localhost"
    if only_here or len(str(settings["token"])) >= SHORTEST_KEY:
        return ""
    return (f"other computers can reach {host}: set SENTRYBOT_SERVER_TOKEN to a key of at least {SHORTEST_KEY} "
            "characters (python -m services.remote_server --new-key makes one)")
