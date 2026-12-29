"""The camera model of Google AI Studio (Gemini)."""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

from .model_gate import ModelGate, Turn
from .ollama_vlm_client import OllamaVLMClient
from .vision_client import VisionClient


class GoogleVLMClient(VisionClient):
    """Same surface as :class:`OllamaVLMClient`; a request that runs cannot be hung up."""

    def __init__(self, config: Optional[Dict[str, Any]] = None, gate: Optional[ModelGate] = None) -> None:
        from modules.ai_provider.services.clients import GoogleAIStudioClient, _sanitize_google_api_key
        from modules.common.config_loader import DEFAULT_GEMINI_MODEL

        cfg = config or {}
        super().__init__(cfg, gate)
        google = cfg.get("google_ai_studio") if isinstance(cfg.get("google_ai_studio"), dict) else cfg
        api_key = _sanitize_google_api_key(google.get("api_key", "")) or _sanitize_google_api_key(
            os.environ.get("GOOGLE_API_KEY", "")
        )
        if not api_key:
            raise RuntimeError("Google AI Studio vision selected but api_key is missing")
        self.model = str(google.get("model", cfg.get("model", DEFAULT_GEMINI_MODEL))).strip() or DEFAULT_GEMINI_MODEL
        self.timeout = float(google.get("request_timeout", cfg.get("timeout_s", 45.0)))
        self._client = GoogleAIStudioClient(
            api_key=api_key,
            model=self.model,
            base_url=str(google.get("base_url", "https://generativelanguage.googleapis.com")).strip(),
            request_timeout=self.timeout,
        )

    def _call_model(self, prompt: str, image_b64: str, tokens: int, turn: Turn) -> str:
        options = {"temperature": 0.3, "num_predict": tokens}
        return str(self._client.generate_with_image(prompt, image_b64, options=options) or "")

    def is_available(self) -> bool:
        return bool(getattr(self._client, "api_key", ""))


def create_vision_llm_client(config: Dict[str, Any], gate: Optional[ModelGate] = None) -> VisionClient:
    """The client of the configured provider."""
    vlm_cfg = config.get("vision_llm", {}) if isinstance(config.get("vision_llm"), dict) else {}
    provider = str(vlm_cfg.get("provider", "ollama")).strip().lower() or "ollama"
    if provider not in {"google", "google_ai_studio", "gemini"}:
        return OllamaVLMClient(vlm_cfg, gate)
    google = config.get("google_ai_studio")
    return GoogleVLMClient({**vlm_cfg, "google_ai_studio": google} if isinstance(google, dict) else vlm_cfg, gate)


__all__ = ["GoogleVLMClient", "create_vision_llm_client"]
