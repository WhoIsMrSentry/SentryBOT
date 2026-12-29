"""One address and one key for what the robot may use on another computer (services/remote_server).

`remote_server` in config/agent.yaml says what is asked there: the brain (chat model), the eyes (camera model,
when the robot's usual one does not answer), the voice and the pictures. The address can also be
SENTRYBOT_SERVER_URL; the key stands only in .env, as SENTRYBOT_SERVER_TOKEN.
"""
from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import logging
import os
from typing import Any, Dict, Mapping, MutableMapping, Optional
from urllib.parse import urlsplit

from .ollama_url import ENV_OLLAMA_URL_NAMES

logger = logging.getLogger("common.remote_server")

_HOME_NAMES = (".local", ".lan", ".home", ".internal", ".localhost", ".ts.net")
_SHARED_BY_VPNS = ipaddress.ip_network("100.64.0.0/10")
_keys: Dict[str, str] = {}  # address -> key, of the servers this program was told about


@dataclass(frozen=True)
class RemoteServer:
    url: str = ""
    key: str = ""
    brain: bool = False
    eyes: bool = False
    eyes_model: str = ""
    voice: bool = False
    pictures: bool = False


def _at_home(host: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.endswith(_HOME_NAMES)
    return address.is_private or address.is_loopback or address in _SHARED_BY_VPNS


def _usable(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme == "https" and host:
        return True
    if parts.scheme == "http" and host and _at_home(host):
        return True
    logger.error("the remote server %s is not used: outside the house the address has to begin with https://", url)
    return False


def read_remote_server(cfg: Mapping[str, Any], env: Optional[Mapping[str, str]] = None) -> RemoteServer:
    env = os.environ if env is None else env
    raw = cfg.get("remote_server")
    raw = raw if isinstance(raw, dict) else {}
    url = str(env.get("SENTRYBOT_SERVER_URL") or raw.get("url") or "").strip().rstrip("/")
    if not url or not _usable(url):
        return RemoteServer()
    return RemoteServer(
        url=url,
        key=str(env.get("SENTRYBOT_SERVER_TOKEN") or "").strip(),
        eyes_model=str(raw.get("eyes_model") or "").strip(),
        **{part: bool(raw.get(part)) for part in ("brain", "eyes", "voice", "pictures")},
    )


def with_key(url: str) -> Dict[str, Dict[str, str]]:
    """What a request to `url` needs besides: `requests.get(url, **with_key(url))`. The key goes only to its server."""
    for address, key in _keys.items():
        if key and (url == address or url.startswith(f"{address}/")):
            return {"headers": {"Authorization": f"Bearer {key}"}}
    return {}


def _section(cfg: Dict[str, Any], *path: str) -> Dict[str, Any]:
    for name in path:
        if not isinstance(cfg.get(name), dict):
            cfg[name] = {}
        cfg = cfg[name]
    return cfg


def connect_remote_server(cfg: Dict[str, Any], env: Optional[MutableMapping[str, str]] = None) -> Dict[str, Any]:
    """Tell every part that is asked on the server where it is; the parts themselves know nothing of each other."""
    env = os.environ if env is None else env
    server = read_remote_server(cfg, env)
    if not server.url:
        return cfg
    _keys[server.url] = server.key
    if server.brain:
        env.update(dict.fromkeys(ENV_OLLAMA_URL_NAMES, server.url))  # everybody who asks Ollama reads one of these
    elif server.eyes:
        _section(cfg, "vlm_bridge", "vision_llm", "second").update(base_url=server.url, model=server.eyes_model)
    if server.voice:
        _section(cfg, "speak", "tts", "remote").update(enabled=True, endpoint=f"{server.url}/tts/synthesize")
    if server.pictures:
        _section(cfg, "display", "remote_image_gen").update(enabled=True, endpoint=server.url)
    return cfg


__all__ = ["RemoteServer", "connect_remote_server", "read_remote_server", "with_key"]
