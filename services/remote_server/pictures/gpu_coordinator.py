from __future__ import annotations

import logging
import threading
from typing import Any, Dict, List

import requests

from .config import RuntimeConfig

logger = logging.getLogger("remote_server.gpu_coordinator")

_EXPANSION_SYSTEM_PROMPT = (
    "You expand short image ideas (in Turkish or English) into a single detailed, high-quality "
    "English visual prompt optimized for MiniMax-H3-Image generation. "
    "Describe subject, composition, environment, materials, lighting, colors, and artistic or "
    "photographic medium concretely. Keep any requested visible text inside quotes. "
    "Output ONLY the final English prompt paragraph with no markdown, no labels, and no commentary."
)


class GpuCoordinator:
    """Coordinates prompt expansion and safe 8 GB VRAM handoff between Ollama and ComfyUI."""

    def __init__(self, cfg: RuntimeConfig) -> None:
        self.cfg = cfg
        self._gpu_lock = threading.Lock()
        self._session = requests.Session()

    @property
    def gpu_lock(self) -> threading.Lock:
        return self._gpu_lock

    def ollama_health(self) -> Dict[str, Any]:
        base = str(self.cfg.ollama_base_url or "").strip().rstrip("/")
        if not base:
            return {"configured": False, "reachable": False, "loaded_models": []}
        try:
            resp = self._session.get(f"{base}/api/ps", timeout=1.2)
            if resp.status_code == 200:
                body = resp.json() if resp.content else {}
                models = [
                    str(item.get("name") or item.get("model") or "")
                    for item in (body.get("models") or [])
                    if isinstance(item, dict)
                ]
                return {"configured": True, "reachable": True, "loaded_models": [m for m in models if m]}
            return {"configured": True, "reachable": False, "error": f"http_{resp.status_code}", "loaded_models": []}
        except Exception as exc:
            return {"configured": True, "reachable": False, "error": str(exc), "loaded_models": []}

    def expand_prompt(self, raw_prompt: str, *, style: str = "", aspect_ratio: str = "") -> str:
        """Expand short/Turkish prompts into detailed English captions using Ollama when available."""
        cleaned = str(raw_prompt or "").strip()
        if not cleaned:
            return ""
        base = str(self.cfg.ollama_base_url or "").strip().rstrip("/")
        model = str(self.cfg.enhance_model or "").strip()
        if not base or not model:
            return f"{cleaned}. {style}".strip(" .") if style else cleaned

        user_msg = f"User request: {cleaned}"
        if style:
            user_msg += f"\nPreferred style: {style}"
        if aspect_ratio:
            user_msg += f"\nTarget canvas aspect ratio: {aspect_ratio}"

        payload = {
            "model": model,
            "stream": False,
            "think": False,
            "options": {"temperature": 0.35, "num_predict": 320},
            "messages": [
                {"role": "system", "content": _EXPANSION_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
        }
        try:
            resp = self._session.post(
                f"{base}/api/chat",
                json=payload,
                timeout=float(self.cfg.enhance_timeout_s),
            )
            if resp.status_code != 200:
                logger.debug("Ollama prompt expansion returned HTTP %s; using raw prompt", resp.status_code)
                return f"{cleaned}. {style}".strip(" .") if style else cleaned
            body = resp.json()
            expanded = str(((body.get("message") or {}).get("content")) or "").strip()
            if expanded:
                return expanded
        except Exception as exc:
            logger.debug("Ollama prompt expansion skipped (%s); using raw prompt", exc)
        return f"{cleaned}. {style}".strip(" .") if style else cleaned

    def unload_ollama_models(self) -> List[str]:
        """Ask Ollama to unload active VRAM runners (`keep_alive: 0`) before ComfyUI starts."""
        if not self.cfg.unload_ollama_before_gen:
            return []
        base = str(self.cfg.ollama_base_url or "").strip().rstrip("/")
        if not base:
            return []

        health = self.ollama_health()
        if not health.get("reachable"):
            return []

        loaded = list(health.get("loaded_models") or [])
        unloaded: List[str] = []
        for model_name in loaded:
            try:
                resp = self._session.post(
                    f"{base}/api/generate",
                    json={"model": model_name, "prompt": "", "keep_alive": 0, "stream": False},
                    timeout=5.0,
                )
                if resp.status_code == 200:
                    unloaded.append(model_name)
            except Exception as exc:
                logger.debug("Failed to unload Ollama model %s: %s", model_name, exc)
        if unloaded:
            logger.info("Unloaded Ollama models from VRAM before ComfyUI run: %s", unloaded)
        return unloaded
