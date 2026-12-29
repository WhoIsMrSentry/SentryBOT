from __future__ import annotations

import time
from typing import Any, Dict, Optional

import requests

from modules.common.remote_server import with_key

from .pcm import PCM

_PROSODY = ("length_scale", "noise_scale", "noise_w")
_HTTP_SESSION: Any = None


def _http_post(req_mod: Any, url: str, **kwargs: Any):
    global _HTTP_SESSION
    post_fn = getattr(req_mod, "post", None)
    if req_mod is requests and getattr(post_fn, "__module__", "") == "requests.api":
        if _HTTP_SESSION is None:
            _HTTP_SESSION = requests.Session()
        return _HTTP_SESSION.post(url, **kwargs)
    return req_mod.post(url, **kwargs)


class TTSBackend:
    def synthesize(self, text: str, **_: Any) -> PCM:
        raise NotImplementedError

    def health(self) -> Dict[str, Any]:
        return {"available": True, "backend": self.__class__.__name__}


class RemoteTTSHttpBackend(TTSBackend):
    """The voice of services/remote_server: the robot's own voices, and copied ones (engine xtts), which are only there."""

    CONNECT_S = 3.0

    def __init__(self, cfg: Any, full_cfg: Dict[str, Any]) -> None:
        remote_cfg = full_cfg.get("remote") or {}
        self.endpoint = str(remote_cfg.get("endpoint") or "").strip()
        self.timeout = float(remote_cfg.get("timeout", 15.0))
        self.rests_s = float(remote_cfg.get("rests_s", 60.0))
        self.engine = str(cfg.engine).strip().lower()
        self.default_language = str(cfg.language)
        self.default_speaker_wav = (full_cfg.get("xtts") or {}).get("speaker_wav")
        self._ask_from = float("-inf")
        if not self.endpoint:
            raise RuntimeError("remote TTS is not configured")

    def synthesize(
        self,
        text: str,
        speaker_wav: Optional[str] = None,
        language: Optional[str] = None,
        voice_key: Optional[str] = None,
        runtime: Optional[Dict[str, Any]] = None,
        **_: Any,
    ) -> PCM:
        if time.monotonic() < self._ask_from:
            raise RuntimeError("the remote server did not answer a moment ago")
        payload: Dict[str, Any] = {"text": text, "engine": self.engine, "language": language or self.default_language}
        if voice_key:
            payload["voice"] = voice_key
        payload["piper"] = {name: value for name, value in (runtime or {}).items() if name in _PROSODY and value is not None}
        if speaker_wav or self.default_speaker_wav:
            payload["speaker_wav"] = speaker_wav or self.default_speaker_wav
        import modules.voice.speak.services.tts as tts_mod

        self._raise_if_cancelled(tts_mod)
        try:
            response = _http_post(
                tts_mod.requests, self.endpoint, json=payload, timeout=(self.CONNECT_S, self.timeout), **with_key(self.endpoint)
            )
            response.raise_for_status()
        except Exception:
            self._ask_from = time.monotonic() + self.rests_s
            raise
        self._raise_if_cancelled(tts_mod)
        return tts_mod._wav_bytes_to_pcm(response.content)

    @staticmethod
    def _raise_if_cancelled(tts_mod: Any) -> None:
        if tts_mod._synth_cancel.is_set():
            raise RuntimeError("synthesis_cancelled")
