"""Hızlı, Dengeli, Derin: how long the language model may think and how many steps it may take.

The profiles are in ``realtime_profile`` of config/agent.yaml; this is the only place that reads and applies them.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping

_WHERE = {
    "num_predict_chat": "chat_num_predict",
    "num_predict_persona": "persona_num_predict",
    "max_steps": "max_steps",
    "subagent_max_steps": "subagent_max_steps",
}


def _section(config: Any) -> Dict[str, Any]:
    section = config.get("realtime_profile") if isinstance(config, Mapping) else None
    return section if isinstance(section, dict) else {}


def profiles(config: Any) -> Dict[str, Dict[str, Any]]:
    """By name; they stand under ``profiles`` or directly in the section."""
    section = _section(config)
    inside = section.get("profiles") if isinstance(section.get("profiles"), dict) else section
    return {str(name): values for name, values in inside.items() if isinstance(values, dict)}


def active(config: Any) -> str:
    return str(_section(config).get("active") or "fast")


def switch(agent: Any, name: Any) -> Dict[str, Any]:
    """From the next answer on the robot works with this profile."""
    wanted, known = str(name or "").strip().lower(), profiles(agent.config)
    if wanted not in known:
        return {"ok": False, "error": f"unknown profile {wanted!r}; there are {', '.join(known)}"}
    values, applied = known[wanted], {}
    for key, attribute in _WHERE.items():
        if key in values:
            setattr(agent, attribute, int(values[key]))
            applied[key] = int(values[key])
    if "max_subagents" in values and hasattr(getattr(agent, "router", None), "set_max"):
        applied["max_subagents"] = agent.router.set_max(int(values["max_subagents"]))
    _section(agent.config)["active"] = wanted
    return {"ok": True, "active": wanted, "applied": applied}


__all__ = ["active", "profiles", "switch"]
