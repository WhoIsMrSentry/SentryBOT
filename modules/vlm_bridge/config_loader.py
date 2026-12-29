from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from modules.common.bind_host import apply_bind_host
from modules.common.config_loader import deep_merge, load_agent_config, require_dict_section, DEFAULT_GEMINI_MODEL
from modules.common.ollama_url import (
    default_ollama_base_url,
    is_bad_ollama_url,
    normalize_ollama_url,
)

DEFAULT_CONFIG: Dict[str, Any] = yaml.safe_load(
    (Path(__file__).parent / "config" / "config.yml").read_text(encoding="utf-8")
)

_REQUIRED_OLLAMA_MODEL = "nemotron-3.5-bolt:e4b"
_ALLOWED_SINGLE_MODELS = frozenset({"nemotron-3.5-bolt:e4b", "sentry:latest", "qwen3.5:9b"})
_GOOGLE_PROVIDERS = frozenset({"google", "google_ai_studio", "gemini"})


def _to_float(raw: Any, fallback: float) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return fallback


def _normalize_ollama_base_url(raw: Any) -> str:
    value = str(raw or "").strip().rstrip("/")
    if not value:
        return ""
    lowered = value.lower()
    for suffix in ("/api/chat", "/api/generate", "/api/tags", "/ollama/chat"):
        if lowered.endswith(suffix):
            return normalize_ollama_url(value[: -len(suffix)].rstrip("/"))
    return normalize_ollama_url(value)


def _to_vlm_chat_endpoint(raw: Any) -> str:
    endpoint = str(raw or "").strip()
    if not endpoint:
        return ""
    lower = endpoint.rstrip("/").lower()
    if lower.endswith("/api/tags"):
        return endpoint[: -len("/api/tags")] + "/api/chat"
    if lower.endswith("/api/chat") or lower.endswith("/api/generate") or lower.endswith("/ollama/chat"):
        return endpoint
    if endpoint.startswith("http://") or endpoint.startswith("https://"):
        return endpoint.rstrip("/") + "/api/chat"
    return endpoint


def _resolve_agent_cfg_path(base_dir: Optional[str]) -> Optional[str]:
    if not base_dir:
        return None

    base = Path(base_dir)
    if base.is_file():
        return str(base)

    return str(base / "config" / "agent.yaml")


def _pick_model(agent_cfg: Dict[str, Any], llm_cfg: Dict[str, Any], ollama_cfg: Dict[str, Any]) -> str:
    for candidate in (
        agent_cfg.get("model"),
        llm_cfg.get("model"),
        llm_cfg.get("primary_model"),
        ollama_cfg.get("model"),
    ):
        text = str(candidate or "").strip()
        if text:
            return text
    return ""


def _enforce_google_policy(cfg: Dict[str, Any], root_cfg: Dict[str, Any]) -> Dict[str, Any]:
    root_agent = require_dict_section(root_cfg, "agent")
    root_llm = require_dict_section(root_cfg, "llm")
    root_google = root_cfg.get("google_ai_studio", {})
    if not isinstance(root_google, dict):
        root_google = {}

    model = (
        str(root_google.get("model", "")).strip()
        or _pick_model(root_agent, root_llm, {})
        or DEFAULT_GEMINI_MODEL
    )
    google_timeout = _to_float(
        root_google.get("request_timeout", root_agent.get("request_timeout", 45.0)),
        45.0,
    )

    llm_cfg = cfg.setdefault("llm", {})
    ollama_cfg = cfg.setdefault("ollama", {})
    vision_cfg = cfg.setdefault("vision_llm", {})
    google_cfg = cfg.setdefault("google_ai_studio", {})

    llm_cfg["provider"] = "google_ai_studio"
    llm_cfg["single_model_mode"] = True
    llm_cfg["primary_model"] = model
    llm_cfg["model"] = model
    llm_cfg["clm_fallback_enabled"] = False
    llm_cfg["clm_fallback_model"] = ""
    llm_cfg["fallback_on_missing_model"] = False
    llm_cfg["fallback_on_error"] = False

    vlm_root = require_dict_section(root_cfg, "vlm_bridge")
    vlm_ollama = vlm_root.get("ollama", {}) if isinstance(vlm_root.get("ollama"), dict) else {}
    explicit_endpoint = str(vlm_ollama.get("endpoint", "")).strip()
    ollama_cfg["endpoint"] = _to_vlm_chat_endpoint(
        explicit_endpoint or "http://127.0.0.1:8080/ollama/chat"
    )
    ollama_cfg["model"] = model
    ollama_cfg["timeout"] = _to_float(ollama_cfg.get("timeout", 12.0), 12.0)

    vision_cfg["enabled"] = bool(vision_cfg.get("enabled", True))
    vision_cfg["provider"] = "google_ai_studio"

    google_cfg.update(
        {
            **root_google,
            "model": model,
            "request_timeout": google_timeout,
        }
    )
    cfg["google_ai_studio"] = google_cfg
    cfg["llm"] = llm_cfg
    cfg["ollama"] = ollama_cfg
    cfg["vision_llm"] = vision_cfg
    return cfg


def _enforce_ollama_policy(
    cfg: Dict[str, Any],
    root_cfg: Dict[str, Any],
    overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    root_agent = require_dict_section(root_cfg, "agent")
    root_llm = require_dict_section(root_cfg, "llm")
    root_ollama = require_dict_section(root_cfg, "ollama")
    vlm_root = require_dict_section(root_cfg, "vlm_bridge")
    vlm_llm = vlm_root.get("llm", {}) if isinstance(vlm_root.get("llm"), dict) else {}
    ov_llm = overrides.get("llm", {}) if isinstance((overrides or {}).get("llm"), dict) else {}

    single_model_mode = bool(
        ov_llm.get(
            "single_model_mode",
            vlm_llm.get("single_model_mode", root_llm.get("single_model_mode", True)),
        )
    )
    explicit_required = str(
        ov_llm.get("required_model")
        or vlm_llm.get("required_model")
        or root_llm.get("required_model")
        or ""
    ).strip()
    required_model = explicit_required or _REQUIRED_OLLAMA_MODEL
    vlm_ollama_cfg = vlm_root.get("ollama", {}) if isinstance(vlm_root.get("ollama"), dict) else {}
    ov_model = str(ov_llm.get("model") or ov_llm.get("primary_model") or "").strip()
    vlm_model = str(vlm_llm.get("model") or vlm_llm.get("primary_model") or "").strip()
    if single_model_mode:
        model = ov_model or vlm_model or _pick_model(root_agent, root_llm, root_ollama) or required_model
    else:
        vlm_ollama_model = str(vlm_ollama_cfg.get("model") or "").strip()
        model = ov_model or vlm_model or vlm_ollama_model or required_model
    if single_model_mode:
        if explicit_required and model != explicit_required:
            raise ValueError(
                f"Ollama profile requires model '{explicit_required}', got '{model}'"
            )
        if not explicit_required and model not in _ALLOWED_SINGLE_MODELS:
            raise ValueError(
                f"Ollama profile requires model in {sorted(_ALLOWED_SINGLE_MODELS)}, got '{model}'"
            )
    active_model = (explicit_required or model or required_model) if single_model_mode else (model or required_model)

    from modules.common.ollama_url import resolve_env_ollama_base_url

    raw_base = (
        resolve_env_ollama_base_url()
        or root_agent.get("ollama_base_url")
        or root_llm.get("base_url")
        or root_ollama.get("base_url")
        or ""
    )
    base_url = _normalize_ollama_base_url(raw_base) if str(raw_base or "").strip() else default_ollama_base_url()

    llm_cfg = cfg.setdefault("llm", {})
    ollama_cfg = cfg.setdefault("ollama", {})
    vision_cfg = cfg.setdefault("vision_llm", {})

    llm_cfg["provider"] = "ollama"
    llm_cfg["single_model_mode"] = single_model_mode
    llm_cfg["primary_model"] = active_model
    llm_cfg["model"] = active_model
    llm_cfg["clm_fallback_enabled"] = False
    llm_cfg["clm_fallback_model"] = ""
    llm_cfg["fallback_on_missing_model"] = False
    llm_cfg["fallback_on_error"] = False

    from modules.common.model_roles import DEFAULT_CHAT_MODEL

    vlm_ollama = vlm_root.get("ollama", {}) if isinstance(vlm_root.get("ollama"), dict) else {}
    explicit_endpoint = str(vlm_ollama.get("endpoint", "")).strip()
    ollama_cfg["endpoint"] = _to_vlm_chat_endpoint(explicit_endpoint or base_url)
    ollama_cfg["model"] = active_model
    if not single_model_mode:
        ollama_cfg["followup_model"] = (
            str(vlm_ollama.get("followup_model") or ollama_cfg.get("followup_model") or "").strip()
            or DEFAULT_CHAT_MODEL
        )
    ollama_cfg["timeout"] = _to_float(
        ollama_cfg.get("timeout", root_ollama.get("request_timeout", 12.0)),
        12.0,
    )

    if isinstance(root_cfg.get("models"), dict) and "models" not in cfg:
        cfg["models"] = dict(root_cfg.get("models", {}))

    vision_cfg["provider"] = str(vision_cfg.get("provider", "ollama")).strip().lower() or "ollama"
    if vision_cfg.get("base_url") in (None, ""):
        vision_cfg["base_url"] = base_url

    cfg["ollama"] = ollama_cfg
    cfg["llm"] = llm_cfg
    cfg["vision_llm"] = vision_cfg
    return cfg


def _enforce_policy(
    cfg: Dict[str, Any],
    root_cfg: Dict[str, Any],
    overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    root_llm = require_dict_section(root_cfg, "llm")
    provider = str(root_llm.get("provider", "ollama")).strip().lower() or "ollama"
    if provider in _GOOGLE_PROVIDERS:
        return _enforce_google_policy(cfg, root_cfg)
    return _enforce_ollama_policy(cfg, root_cfg, overrides=overrides)


def load_config(base_dir: Optional[str] = None, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    agent_cfg_path = _resolve_agent_cfg_path(base_dir)
    root_cfg = load_agent_config(agent_cfg_path)
    vlm_cfg = require_dict_section(root_cfg, "vlm_bridge")

    cfg: Dict[str, Any] = deep_merge(DEFAULT_CONFIG, vlm_cfg)
    if overrides:
        cfg = deep_merge(cfg, {k: v for k, v in overrides.items() if v is not None})

    root_google = root_cfg.get("google_ai_studio", {})
    if isinstance(root_google, dict) and root_google:
        cfg["google_ai_studio"] = deep_merge(
            cfg.get("google_ai_studio", {}) if isinstance(cfg.get("google_ai_studio"), dict) else {},
            root_google,
        )

    cfg = _enforce_policy(cfg, root_cfg, overrides=overrides)
    from modules.gateway.url import resolve_gateway_base_url, rewrite_loopback_urls

    cfg = rewrite_loopback_urls(cfg, resolve_gateway_base_url(root_cfg))
    _apply_ollama_url_guard(cfg)
    return apply_bind_host(cfg, "VLM_HOST")


def _apply_ollama_url_guard(cfg: Dict[str, Any]) -> None:
    """Single-pass Ollama URL guard using canonical ollama_url helpers."""
    agent_cfg = cfg.get("agent") if isinstance(cfg.get("agent"), dict) else {}
    ollama_cfg = cfg.get("ollama") if isinstance(cfg.get("ollama"), dict) else {}

    candidates = [
        ollama_cfg.get("base_url"),
        ollama_cfg.get("url"),
        agent_cfg.get("ollama_base_url"),
        agent_cfg.get("base_url"),
        agent_cfg.get("ollama_url"),
    ]

    selected = next(
        (c for c in candidates if c and not is_bad_ollama_url(c)),
        default_ollama_base_url(),
    )
    normalized = normalize_ollama_url(selected)

    ollama_cfg["base_url"] = normalized
    cfg["ollama"] = ollama_cfg
    if isinstance(agent_cfg, dict):
        agent_cfg["ollama_base_url"] = normalized
        cfg["agent"] = agent_cfg

