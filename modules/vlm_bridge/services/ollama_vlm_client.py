"""The camera model on the PC, through Ollama's HTTP API; another server can stand in while the PC is away."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

import requests

from modules.common.model_roles import DEFAULT_VISION_MODEL
from modules.common.ollama_url import default_ollama_base_url, normalize_ollama_url
from modules.common.remote_server import with_key

from .droppable_http import DroppableRequest
from .model_gate import Dropped, ModelGate, Turn
from .vision_client import VisionClient

logger = logging.getLogger("vlm_bridge.ollama_vlm_client")


class OllamaVLMClient(VisionClient):
    def __init__(self, config: Optional[Dict[str, Any]] = None, gate: Optional[ModelGate] = None) -> None:
        cfg = config or {}
        super().__init__(cfg, gate)
        self.base_url = normalize_ollama_url(cfg.get("base_url") or default_ollama_base_url()).rstrip("/")
        self.model = str(cfg.get("model", DEFAULT_VISION_MODEL))
        self.timeout = float(cfg.get("timeout_s", 30.0))
        self.num_ctx = int(cfg.get("num_ctx", 8192))
        self.keep_alive: Any = cfg.get("keep_alive", -1)
        second = cfg.get("second") or {}
        self.second_url = str(second.get("base_url") or "").rstrip("/")
        self.second_model = str(second.get("model") or self.model)
        self._pc_rests_s = float(second.get("pc_rests_s", 60.0))
        self._ask_pc_from = float("-inf")

    def _call_model(self, prompt: str, image_b64: str, tokens: int, turn: Turn) -> str:
        if not self.second_url or time.monotonic() >= self._ask_pc_from:
            try:
                return self._ask(self.base_url, self.model, prompt, image_b64, tokens, turn)
            except Exception as exc:
                if not self.second_url or isinstance(exc, Dropped):
                    raise
                self._ask_pc_from = time.monotonic() + self._pc_rests_s
                logger.warning("the PC did not answer (%s), the second server looks", exc)
        return self._ask(self.second_url, self.second_model, prompt, image_b64, tokens, turn)

    def _ask(self, url: str, model: str, prompt: str, image_b64: str, tokens: int, turn: Turn) -> str:
        request = DroppableRequest(f"{url}/api/chat", self.timeout, **with_key(url))
        turn.on_drop(request.hang_up)
        answer = request.post({
            "model": model,
            "messages": [{"role": "user", "content": prompt, "images": [image_b64]}],
            "stream": False,
            "think": False,
            "keep_alive": self.keep_alive,
            "options": {"temperature": 0.3, "num_predict": tokens, "num_ctx": self.num_ctx},
        })
        return str((answer.get("message") or {}).get("content") or answer.get("response") or "")

    def is_available(self) -> bool:
        """Whether anybody answers at all."""
        return any(self._answers_at(url) for url in (self.base_url, self.second_url) if url)

    @staticmethod
    def _answers_at(url: str) -> bool:
        try:
            return requests.get(f"{url}/api/tags", timeout=3.0, **with_key(url)).status_code == 200
        except requests.RequestException:
            return False


__all__ = ["OllamaVLMClient"]
