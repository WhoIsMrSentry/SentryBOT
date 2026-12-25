"""Compatibility helpers for invoking Ollama SDK ``Client.chat`` across versions."""
from __future__ import annotations

import inspect
import logging
import re
from typing import Any, Dict

logger = logging.getLogger("common.ollama_compat")

_OPTIONAL_CHAT_KWARGS = ("think", "priority", "keep_alive")
_UNEXPECTED_KW_RE = re.compile(r"unexpected keyword argument ['\"]?([a-zA-Z0-9_]+)['\"]?")


def chat_accepts_kwarg(client: Any, name: str) -> bool:
    """Return True if ``client.chat`` explicitly accepts ``name`` or ``**kwargs``."""
    chat_fn = getattr(client, "chat", None)
    if chat_fn is None:
        return False
    try:
        sig = inspect.signature(chat_fn)
    except (TypeError, ValueError):
        if name == "priority":
            return hasattr(client, "supports_priority")
        return True
    if name in sig.parameters:
        return True
    return any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())


_warned = False


def _go_without(call_kwargs: Dict[str, Any], name: str) -> None:
    """Leave out what this version of the package does not know, and say so if it makes every answer late."""
    global _warned
    if call_kwargs.pop(name) is False and name == "think" and not _warned:
        _warned = True
        logger.warning(
            "This ollama package cannot switch thinking off: the model thinks for seconds before each answer. "
            "Update it with: pip install -U 'ollama>=0.6'"
        )


def call_ollama_chat(
    client: Any,
    *,
    optional_kwargs: tuple[str, ...] = _OPTIONAL_CHAT_KWARGS,
    **kwargs: Any,
) -> Any:
    """Invoke ``client.chat(**kwargs)``, dropping unsupported optional kwargs cleanly."""
    call_kwargs = dict(kwargs)
    for opt in optional_kwargs:
        if opt in call_kwargs and not chat_accepts_kwarg(client, opt):
            _go_without(call_kwargs, opt)

    for _ in range(len(optional_kwargs) + 1):
        try:
            return client.chat(**call_kwargs)
        except TypeError as exc:
            msg = str(exc)
            match = _UNEXPECTED_KW_RE.search(msg)
            stripped = False
            if match:
                bad_key = match.group(1)
                if bad_key in optional_kwargs and bad_key in call_kwargs:
                    _go_without(call_kwargs, bad_key)
                    stripped = True
            if not stripped:
                for opt in optional_kwargs:
                    if opt in call_kwargs and f"'{opt}'" in msg:
                        _go_without(call_kwargs, opt)
                        stripped = True
                        break
            if not stripped:
                raise
    return client.chat(**call_kwargs)


__all__ = ["call_ollama_chat", "chat_accepts_kwarg"]
