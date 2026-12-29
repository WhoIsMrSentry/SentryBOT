from __future__ import annotations
from fastapi import APIRouter
import requests
import threading
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Timer, Lock
from typing import TYPE_CHECKING, Any, Callable

from modules.voice.speech.services.wake_phrase import contains_wakeword, strip_wakewords

if TYPE_CHECKING:
    from modules.voice.speech.xSpeechService import SpeechService

logger = logging.getLogger("speech.api")

_GATEWAY_BASE = "http://127.0.0.1:8080"
_INTERACTIONS_ENGINE: Any | None = None
_SPEECH_LISTENER: Callable[..., Any] | None = None
_VOICE_LISTENER: Callable[[bool], Any] | None = None
# Lights, face and subtitle are told in order, but never by the thread that reads the microphone.
_TELL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="speech-events")


def set_interactions_engine(engine: Any | None) -> None:
    global _INTERACTIONS_ENGINE
    _INTERACTIONS_ENGINE = engine


def set_speech_listener(listener: Callable[..., Any] | None, on_voice: Callable[[bool], Any] | None = None) -> None:
    """Hand final transcripts straight to `listener(text, language, ts=, voice_speaker=)`.

    `on_voice(True)` comes as soon as somebody begins to talk, `on_voice(False)` when no words came of it.
    """
    global _SPEECH_LISTENER, _VOICE_LISTENER
    _SPEECH_LISTENER, _VOICE_LISTENER = listener, on_voice


def sound_direction(service: Any) -> dict:
    """Where the last sound came from; also called directly by neighbours in the same process."""
    angle = getattr(service, "last_angle", None)
    if angle is None:
        return {"ok": False, "angle": None, "ts": 0.0, "fresh": False}
    ts = float(getattr(service, "last_angle_ts", 0.0) or 0.0)
    return {"ok": True, "angle": angle, "ts": ts, "fresh": ts <= 0.0 or (time.time() - ts) <= 3.0}


def _gw(path: str) -> str:
    return f"{_GATEWAY_BASE.rstrip('/')}/{path.lstrip('/')}"


def _barge_in_urls() -> tuple[str, ...]:
    return (
        _gw("/speak/stop"),
        _gw("/agent/speech/interrupt"),
        _gw("/speech/start"),
    )


def _notify_autonomy(
    text: str = "",
    language: str = "",
    voice_speaker: dict | None = None,
    ts: float = 0.0,
):
    """Tell the brain first ("dur" is urgent), then show the recognized text on the OLED face."""
    _push_final_transcript(text, language, voice_speaker, float(ts or time.time()))
    if text:
        _show_subtitle(text, 5.0)


def _show_subtitle(text: str, duration_s: float) -> None:
    try:
        requests.post(_gw("/oled_faces/stt_text"), json={"text": text, "duration_s": duration_s}, timeout=0.2)
    except Exception as exc:
        logger.debug("subtitle not shown: %s", exc)


def _push_final_transcript(text: str, language: str, voice_speaker: dict | None, ts: float) -> None:
    if _SPEECH_LISTENER is not None:
        name = str(voice_speaker.get("name") or "") if isinstance(voice_speaker, dict) else ""
        _SPEECH_LISTENER(text, language, ts=ts, voice_speaker=name)
        return
    payload: dict = {"text": text, "language": language, "final": True, "ts": ts}
    if voice_speaker and isinstance(voice_speaker, dict):
        payload["voice_speaker"] = {
            "name": str(voice_speaker.get("name") or ""),
            "similarity": float(voice_speaker.get("similarity", 0.0) or 0.0),
            "margin": float(voice_speaker.get("margin", 0.0) or 0.0),
        }
    try:
        requests.post(
            _gw("/autonomy/speech"),
            json=payload,
            timeout=0.5,
        )
        return
    except Exception:
        pass
    try:
        requests.post(_gw("/autonomy/interaction"), timeout=0.1)
    except Exception:
        pass


def _push_interaction_event(event_type: str, data: dict | None = None):
    engine = _INTERACTIONS_ENGINE
    if engine is not None and hasattr(engine, "push_event"):
        try:
            engine.push_event(event_type, data or {})
            return
        except Exception:
            pass
    try:
        requests.post(
            _gw("/interactions/event"),
            json={"type": event_type, "data": data or {}},
            timeout=0.1,
        )
    except Exception:
        pass


def _emit_speech_event(name: str, data: dict | None = None):
    _TELL.submit(_push_interaction_event, name, data)


def _barge_in_for_wakeword(listening: bool = False) -> None:
    for url in _barge_in_urls():
        if listening and url.endswith("/speech/start"):
            continue  # it would throw away the words that follow the robot's name
        try:
            requests.post(url, json={}, timeout=0.25)
        except Exception:
            pass
    logger.info("Wakeword barge-in: stopped TTS and opened listening")


def get_router(service: SpeechService, gateway_base_url: str = "") -> APIRouter:
    global _GATEWAY_BASE
    if gateway_base_url:
        _GATEWAY_BASE = str(gateway_base_url).rstrip("/")
    router = APIRouter()

    @router.get("/speech/status")
    async def status():
        stt = service.stt_status() if hasattr(service, "stt_status") else {}
        suppressed = bool(getattr(service, "is_stt_suppressed", lambda: False)())
        rem_fn = getattr(service, "suppress_remaining_s", None)
        mic_fn = getattr(service, "mic_metrics", None)
        return {
            "ok": bool(stt.get("available", False)),
            "listening": service.listening,
            "model_ready": bool(stt.get("available", False)),
            "stt_available": bool(stt.get("available", False)),
            "stt_suppressed": suppressed,
            "stt_suppress_remaining_s": float(rem_fn()) if callable(rem_fn) else 0.0,
            "mic": mic_fn() if callable(mic_fn) else {"rms": round(float(getattr(service, "_last_audio_level", 0.0) or 0.0), 5)},
            "stt": stt,
        }

    last: dict | None = {"text": None, "language": getattr(service, "source_language", "tr"), "ts": 0.0}
    last_partial_text = ""
    last_partial_ts = 0.0
    speaking = False
    speaking_lock = Lock()
    end_timer: Timer | None = None
    _pending_text = ""
    _pending_language = ""
    _pending_already_transcribed = False

    def _mark_speaking(val: bool) -> bool:
        nonlocal speaking
        with speaking_lock:
            if speaking == val:
                return False
            speaking = val
            return True

    def _end_speech() -> None:
        if _mark_speaking(False):
            _emit_speech_event("speech.end")

    def _schedule_speech_end(delay: float = 2.0) -> None:
        nonlocal end_timer
        _keep_speaking()
        end_timer = Timer(delay, _end_speech)
        end_timer.daemon = True
        end_timer.start()

    def _keep_speaking() -> None:
        if end_timer is not None:
            end_timer.cancel()

    def _on_voice(started: bool) -> None:
        """Eyes, lights and ears show that the robot listens long before it knows the words."""
        if started:
            _keep_speaking()
            _mark_speaking(True)
            _emit_speech_event("speech.user_started")
        else:
            _end_speech()
        if _VOICE_LISTENER is not None:
            _VOICE_LISTENER(started)

    def _execute_final(ended_at: float):
        nonlocal last, _pending_text, _pending_language, _pending_already_transcribed, last_partial_text
        text = _pending_text
        language = _pending_language or getattr(service, "source_language", "tr")
        already_transcribed = _pending_already_transcribed
        _pending_text = ""
        _pending_language = ""
        _pending_already_transcribed = False
        if not text:
            return

        if hasattr(service, "finalize_stt"):
            try:
                fin_text, fin_lang = service.finalize_stt(
                    text, language=language, already_transcribed=already_transcribed
                )
            except TypeError:
                fin_text, fin_lang = service.finalize_stt(text)
            if fin_text:
                text = fin_text
            if fin_lang:
                language = fin_lang

        if hasattr(service, "filter_wakeword_transcript"):
            text, language = service.filter_wakeword_transcript(text, language)
            if not text:
                logger.info("Ignoring wakeword-only/echo transcript")
                last_partial_text = ""
                _on_voice(False)
                return

        if not language or language == "tr":
            try:
                from modules.voice.speak.services.lang_detect import detect_text_language
                detected = detect_text_language(text, default=language or "tr")
                if detected:
                    language = detected
            except Exception:
                pass

        if hasattr(service, "source_language"):
            service.source_language = language

        voice_hint = getattr(service, "last_voice_speaker", None)
        last = {
            "text": text or None,
            "final": True,
            "confidence": 1.0,
            "language": language,
            "voice_speaker": voice_hint if isinstance(voice_hint, dict) else None,
            "ts": ended_at,
        }
        if text:
            logger.info("STT >>> %s (lang=%s voice=%s)", text, language, (voice_hint or {}).get("name", "-"))
        else:
            logger.debug("stt final empty")
        last_partial_text = ""
        if text:
            final_spoken = text
            _emit_speech_event(
                "speech.final",
                {
                    "text": final_spoken,
                    "language": language,
                    "voice_speaker": (voice_hint or {}).get("name") if isinstance(voice_hint, dict) else None,
                },
            )
            threading.Thread(
                target=_notify_autonomy,
                args=(final_spoken, language, voice_hint if isinstance(voice_hint, dict) else None, float(last["ts"])),
                daemon=True,
            ).start()
            _mark_speaking(True)
            _emit_speech_event("speech.start")
            _schedule_speech_end()

    def _cb(r):
        nonlocal last, last_partial_text, last_partial_ts, _pending_text, _pending_language, _pending_already_transcribed
        now = time.time()
        text = (r.text or "").strip()
        r_lang = getattr(r, "language", None)
        if r_lang:
            _pending_language = str(r_lang)
            _pending_already_transcribed = True

        if r.is_final:
            if not text and not _pending_text:
                return
            _pending_text = text or _pending_text
            _execute_final(float(getattr(r, "ended_at", 0.0) or now))
        else:
            if text and contains_wakeword(text):
                remainder = strip_wakewords(text)
                if len(remainder.split()) < 2:
                    threading.Thread(target=_barge_in_for_wakeword, args=(service.listening,), daemon=True).start()

            # Throttle partial logs to avoid log spam but keep visibility.
            if text and (text != last_partial_text or (now - last_partial_ts) >= 0.35):
                logger.info("STT (partial) >>> %s", text)
                last_partial_text = text
                last_partial_ts = now
                _TELL.submit(_show_subtitle, text, 3.0)

    ears = getattr(service, "ears", None)
    if ears is not None:
        ears.on_change(lambda called, _heard: _emit_speech_event(f"speech.listen.{'start' if called else 'end'}"))
    if hasattr(service, "set_default_callback"):
        service.set_default_callback(_cb)
    if hasattr(service, "set_voice_listener"):
        service.set_voice_listener(_on_voice)

    @router.post("/speech/start")
    async def start(body: dict | None = None):
        was_listening = service.listening
        logger.info("speech start requested (was_listening=%s)", was_listening)
        stt = service.stt_status() if hasattr(service, "stt_status") else {}
        if not stt.get("available", False):
            logger.warning(
                "speech start rejected: stt unavailable primary_language=%s reason=%s",
                stt.get("primary_language"),
                stt.get("reason"),
            )
            return {"ok": False, "listening": False, "reason": "stt_unavailable", "stt": stt}
        wakeword = str((body or {}).get("wakeword") or "") if isinstance(body, dict) else ""
        if hasattr(service, "on_wakeword_triggered"):
            service.on_wakeword_triggered(wakeword)
        elif hasattr(service, "clear_utterance_buffer"):
            service.clear_utterance_buffer()
        service.start_background(on_result=_cb)
        logger.info("speech start handled (listening=%s)", service.listening)
        return {"ok": True, "listening": service.listening, "stt": stt}

    @router.post("/speech/stop")
    async def stop():
        service.stop()
        _emit_speech_event("speech.listen.end")
        if _mark_speaking(False):
            _emit_speech_event("speech.end")
        return {"ok": True, "listening": service.listening}

    @router.get("/speech/last")
    async def last_result():
        return last or {}

    @router.get("/speech/direction")
    async def direction():
        return sound_direction(service)

    @router.post("/speech/track/start")
    async def track_start():
        try:
            service.track_start()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @router.post("/speech/track/stop")
    async def track_stop():
        try:
            service.track_stop()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @router.get("/speech/track/status")
    async def track_status():
        return service.track_status()

    @router.post("/speech/stt/suppress")
    async def stt_suppress(body: dict | None = None):
        payload = body if isinstance(body, dict) else {}
        enabled = bool(payload.get("enabled", True))
        raw_ttl = payload.get("ttl_s")
        ttl_s = 15.0
        if raw_ttl is not None:
            try:
                ttl_s = max(0.5, min(300.0, float(raw_ttl)))
            except Exception:
                ttl_s = 15.0
        if hasattr(service, "set_stt_suppressed"):
            try:
                service.set_stt_suppressed(enabled, ttl_s=ttl_s)
            except TypeError:
                service.set_stt_suppressed(enabled)
        rem_fn = getattr(service, "suppress_remaining_s", None)
        return {
            "ok": True,
            "suppressed": enabled,
            "ttl_s": ttl_s if enabled else 0.0,
            "remaining_s": float(rem_fn()) if callable(rem_fn) else (ttl_s if enabled else 0.0),
        }

    return router
