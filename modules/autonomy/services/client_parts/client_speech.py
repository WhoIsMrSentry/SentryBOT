from __future__ import annotations

from datetime import datetime
import logging
import time
from typing import Any, Callable, Dict

logger = logging.getLogger("autonomy.client")


class ClientSpeechMixin:
    """Speech, Speak (TTS), STT, and Ollama chat methods for ServiceClient."""

    urls: Dict[str, str]
    speech_quiet_cfg: Dict[str, Any]
    speech_stream_cfg: Dict[str, Any]
    request_timeouts: Dict[str, Any]
    _post: Callable[..., Any]
    _get: Callable[..., Any]
    _async_post: Callable[..., Any]
    _async_get: Callable[..., Any]

    @staticmethod
    def _parse_hhmm(value: Any) -> tuple[int, int] | None:
        from modules.common.time_utils import parse_hhmm
        return parse_hhmm(value)

    def _quiet_hours_active(self) -> bool:
        cfg = self.speech_quiet_cfg
        if not bool(cfg.get("enabled", False)):
            return False
        start = self._parse_hhmm(cfg.get("start", "23:00"))
        end = self._parse_hhmm(cfg.get("end", "07:00"))
        if start is None or end is None:
            return False
        now_dt = datetime.now()
        now = now_dt.hour * 60 + now_dt.minute
        start_m = start[0] * 60 + start[1]
        end_m = end[0] * 60 + end[1]
        if start_m == end_m:
            return True
        if start_m < end_m:
            return start_m <= now < end_m
        return now >= start_m or now < end_m

    def is_quiet_time(self) -> bool:
        """True during the configured night hours."""
        return self._quiet_hours_active()

    def speak(self, text: str, tone=None, engine=None, language=None, trace_id=None, voice=None) -> Any:
        payload = self._build_speak_payload(
            text, tone=tone, engine=engine, language=language, trace_id=trace_id, voice=voice,
        )
        return self._post("speak", "/say", payload)

    def _build_speak_payload(
        self,
        text: str,
        tone=None,
        engine=None,
        language=None,
        trace_id=None,
        voice=None,
    ) -> Dict[str, Any]:
        text_value = str(text or "")
        if self._quiet_hours_active():
            max_chars = int(self.speech_quiet_cfg.get("max_chars", 120))
            prefix = str(self.speech_quiet_cfg.get("prefix", "")).strip()
            if max_chars > 0 and len(text_value) > max_chars:
                text_value = text_value[: max_chars - 3].rstrip() + "..."
            if prefix:
                text_value = f"{prefix}{text_value}"
            if tone is None:
                tone = self.speech_quiet_cfg.get("tone", "calm")
        payload = {"text": text_value}
        if tone:
            payload["tone"] = tone
        if engine:
            payload["engine"] = engine
        if language:
            payload["language"] = str(language)
        if trace_id:
            payload["trace_id"] = str(trace_id)
        if voice:
            payload["voice"] = str(voice).strip()
        return payload

    def _build_stream_payload(self, text: str, max_chunk_chars=None, **voice: Any) -> Dict[str, Any]:
        payload = self._build_speak_payload(text, **voice)
        limit = max_chunk_chars if max_chunk_chars is not None else self.speech_stream_cfg.get("stream_max_chunk_chars")
        if limit:
            payload["max_chunk_chars"] = int(limit)
        return payload

    def prepare_speech(self, text: str, tone=None, engine=None, language=None, trace_id=None, voice=None) -> Any:
        """Have the sentence after the one now playing voiced, so that it can follow at once."""
        if not bool(self.speech_stream_cfg.get("use_stream_tts", False)):
            return None
        payload = self._build_stream_payload(text, tone=tone, engine=engine, language=language, voice=voice)
        timeout = float(self.request_timeouts.get("speak_stream_start_s", 4.0))
        return self._post("speak", "/prepare", payload, timeout_s=timeout)

    def speak_stream(
        self,
        text: str,
        tone=None,
        engine=None,
        language=None,
        max_chunk_chars=None,
        trace_id=None,
        voice=None,
    ) -> Any:
        payload = self._build_stream_payload(
            text, max_chunk_chars, tone=tone, engine=engine, language=language, trace_id=trace_id, voice=voice,
        )
        if not str(payload.get("text", "")).strip():
            return {"ok": False, "error": "text is empty"}

        start_timeout = float(self.request_timeouts.get("speak_stream_start_s", 4.0))
        resp = self._post("speak", "/say_stream", payload, timeout_s=start_timeout)
        if not resp or not resp.get("ok"):
            return self.speak(
                text, tone=tone, engine=engine, language=language, trace_id=trace_id, voice=voice,
            )

        job_id = str(resp.get("job_id") or "").strip()
        if not job_id:
            return resp

        poll_s = max(0.02, float(self.speech_stream_cfg.get("stream_poll_interval_s", 0.12)))
        max_wait = max(poll_s, min(300.0, float(self.speech_stream_cfg.get("stream_max_wait_s", 90.0))))
        max_polls = max(1, int(max_wait / poll_s) + 2)
        deadline = time.time() + max_wait
        polls = 0
        while time.time() < deadline and polls < max_polls:
            try:
                from modules.gateway.readiness import is_gateway_stopping

                if is_gateway_stopping():
                    return {"ok": False, "status": "interrupted", "job_id": job_id, "reason": "gateway_stopping"}
            except Exception:
                pass
            polls += 1
            status = self._get("speak", f"/jobs/{job_id}", params={"wait_s": 1.0}, timeout_s=3.0)
            if not isinstance(status, dict):
                time.sleep(poll_s)
                continue
            job = status.get("job") if isinstance(status.get("job"), dict) else status
            state = str(job.get("status") or "").strip().lower()
            if state in {"done", "failed", "interrupted"}:
                if state == "failed":
                    logger.warning("speak_stream failed (job=%s): %s", job_id, job.get("error"))
                return {"ok": state != "failed", "status": state, "job": job, "job_id": job_id}
            time.sleep(poll_s)
        return {"ok": False, "error": "stream_timeout", "job_id": job_id}

    def speak_preferred(self, text: str, tone=None, engine=None, language=None, trace_id=None, voice=None) -> Any:
        if bool(self.speech_stream_cfg.get("use_stream_tts", False)):
            return self.speak_stream(
                text, tone=tone, engine=engine, language=language, trace_id=trace_id, voice=voice,
            )
        return self.speak(text, tone=tone, engine=engine, language=language, trace_id=trace_id, voice=voice)

    def chat_line(self, prompt: str, language: str) -> Any:
        """Ask for one short line; gives up soon, because a late greeting is worse than a plain one."""
        timeout = float(self.request_timeouts.get("ollama_line_s", 6.0))
        return self.chat(prompt, source_lang=language, response_lang=language, timeout_s=timeout, own_wait_s=timeout)

    def chat(
        self,
        query: str,
        apply_actions: bool | None = None,
        source_lang: str | None = None,
        response_lang: str | None = None,
        timeout_s: float | None = None,
        own_wait_s: float | None = None,
    ) -> Any:
        params: dict[str, Any] = {"query": query}
        if own_wait_s is not None:  # nobody asked for it: whoever did goes first
            params["own_wait_s"] = own_wait_s
        if apply_actions is not None:
            params["apply_actions"] = str(bool(apply_actions)).lower()
        if source_lang:
            params["source_lang"] = str(source_lang)
        if response_lang:
            params["response_lang"] = str(response_lang)
        timeout = float(timeout_s or self.request_timeouts.get("ollama_chat_s", 20.0))
        return self._post("ollama", "/chat", None, params=params, timeout_s=timeout)

    def get_speech_direction(self) -> Any:
        return self._get("speech", "/direction")

    def get_last_speech(self) -> Any:
        return self._get("speech", "/last")

    def set_speech_tracking(self, enabled: bool) -> Any:
        endpoint = "/track/start" if enabled else "/track/stop"
        return self._post("speech", endpoint)

    def set_stt_suppressed(self, suppressed: bool) -> Any:
        return self._post("speech", "/stt/suppress", {"enabled": bool(suppressed)}, timeout_s=0.25)

    def stop_speaking(self) -> Any:
        return self._post("speak", "/stop", timeout_s=0.35)

    def start_speech_listening(self) -> Any:
        return self._post("speech", "/start", timeout_s=0.35)

    def translate(self, text: str, source_lang: str, target_lang: str) -> Any:
        params = {
            "text": str(text or ""),
            "source_lang": str(source_lang or "auto"),
            "target_lang": str(target_lang or "en"),
        }
        return self._post("ollama", "/translate", None, params=params)

    def select_persona(self, name: str) -> Any:
        return self._post("ollama", "/persona/select", {"name": name})

    async def async_speak(self, text: str, tone: str = "neutral",
                          language: str = "tr", pitch_shift: float = 0.0,
                          speed: float = 1.0) -> dict:
        return await self._async_post(
            "speak", "/say",
            json={
                "text": text,
                "tone": tone,
                "language": language,
                "pitch_shift": pitch_shift,
                "speed": speed,
            },
            timeout=4.0,
        )

    async def async_chat(self, message: str, source_lang: str = "tr",
                         response_lang: str = "tr") -> dict:
        return await self._async_post(
            "ollama", "/chat",
            params={
                "query": message,
                "source_lang": source_lang,
                "response_lang": response_lang,
            },
            timeout=25.0,
        )
