from __future__ import annotations

import argparse
import copy
import logging
import threading
from threading import Event, Lock
import time
from typing import Any, Callable, Optional
from fastapi import FastAPI

from modules.common.bind_host import apply_bind_host

from modules.voice.speech.config_loader import load_config, load_audio_router_config
from modules.voice.speech.services.recognizer import Recognizer, RecognitionResult
from modules.voice.speech.services.pan_tilt import PanTiltController
from modules.voice.speech.services.ears import Ears, LastSound
from modules.voice.speech.services.turn_text import is_urgent
from modules.voice.speech.services.wake_phrase import is_wakeword_echo_transcript, names_a_topic, strip_wakeword_prefix
from modules.voice.audio_router import get_audio_router
from modules.voice.echo_canceller import EchoCanceller
from .services.audio_filters import SpeechAudioFilterMixin
from .services.sound_tracking import SpeechSoundTrackingMixin

try:
    from modules.common.logger import init_logging as _init_global_logging  # type: ignore
    _init_global_logging()
except Exception:
    pass

logger = logging.getLogger("speech")


def compute_voice_speaker_hint(pcm_bytes: bytes) -> Optional[dict]:
    """Voiceprint lookup of the just-captured utterance (best-effort, never raises).

    Uses the speaker_id MVP singleton; returns the identify payload when the
    voice matches an enrolled profile, else None. Ready for Pi ECM upgrades.
    """
    try:
        import numpy as np

        from modules.voice.speaker_id.xSpeakerIdService import get_default

        svc = get_default()
        if svc is None or not svc.enabled or not svc.store.count():
            return None
        pcm = np.frombuffer(bytes(pcm_bytes or b""), dtype=np.int16).astype(np.float32) / 32768.0
        if pcm.size < 6400:                       # <0.4 s @16k: skip, too little speech
            return None
        res = svc.identify(pcm, 16000)
        if isinstance(res, dict) and res.get("known"):
            return res
    except Exception:
        return None
    return None


class SpeechService(SpeechAudioFilterMixin, SpeechSoundTrackingMixin):
    """High-level facade to run audio capture and speech recognition."""

    def __init__(self, config_path: Optional[str] = None):
        self.cfg = load_config(config_path)
        self._stop_event = Event()
        self._listening = False
        self.always_listening = bool(self.cfg.get("listening", False) or self.cfg.get("auto_start", False))
        self._listen_lock = Lock()
        self._result_lock = Lock()
        self._on_result_cb: Optional[Callable[[RecognitionResult], None]] = None
        self._default_result_cb: Optional[Callable[[RecognitionResult], None]] = None
        self.last_result: dict[str, Any] = {}
        self._thread = None
        
        # Initialize audio router
        audio_router_cfg = load_audio_router_config()
        self._audio_router = get_audio_router(audio_router_cfg)
        self._audio_router.start()
        
        rec_cfg = dict(self.cfg.get("recognition", {}) or {})
        rec_cfg["channels"] = 1  # _direction_wrapper outputs mono PCM
        self._last_frame_echo_suppressed = False
        self._echo_canceller = EchoCanceller() if (self.cfg.get("audio") or {}).get("echo_canceller") else None
        self._last_wakeword_ts = 0.0
        self._last_wakeword_label = ""
        self.ears = Ears(self.cfg.get("wakeword_required", False), float(self.cfg.get("listen_window_sec", 12.0)))
        self._last_sound = LastSound()
        self.on_stop_word: Optional[Callable[[str], None]] = None
        self._voice_listener: Optional[Callable[[bool], None]] = None
        self.recognizer = Recognizer(
            rec_cfg,
            on_turn_cue=self._on_turn_cue,
            on_partial=self._show_partial,
            should_suppress_speech_fn=lambda: bool(getattr(self, "_last_frame_echo_suppressed", False)),
            is_addressed=lambda: self.ears.open,
            on_called=self._on_called,
        )
        self.source_language = str(rec_cfg.get("source_language") or rec_cfg.get("language") or "tr")
        self._default_language = str(rec_cfg.get("default_language") or self.source_language or "tr")
        self._auto_language = bool(rec_cfg.get("auto_language", True))
        self._auto_switch_model = bool(rec_cfg.get("auto_switch_model", True))
        self._dual_decode_margin = float(rec_cfg.get("dual_decode_margin", 0.6))
        self._prefer_online_detect = bool(rec_cfg.get("prefer_online_detect", True))
        self._dual_decode_only_if_ambiguous = bool(rec_cfg.get("dual_decode_only_if_ambiguous", True))
        self._utterance_pcm = bytearray()
        self.last_voice_speaker: Optional[dict] = None
        self._max_utterance_bytes = int(
            rec_cfg.get("utterance_buffer_sec", 20) or 20
        ) * int(rec_cfg.get("samplerate", 16000) or 16000) * 2
        self._secondary_recognizer: Optional[Recognizer] = None
        self._extra_recognizers: dict[str, Recognizer] = {}
        self._last_audio_level = 0.0
        self._stt_input_gain = float(rec_cfg.get("input_gain", 1.0))

        # Audio router will provide the stream
        dir_cfg = self.cfg.get("direction", {}) if isinstance(self.cfg.get("direction"), dict) else {}
        self.direction_enabled = bool(dir_cfg.get("enabled", False))
        if self.direction_enabled:
            from modules.voice.speech.services.direction import ArrayGeometry, DirectionEstimator
            geom = ArrayGeometry(
                mic_distance_m=float(dir_cfg.get("mic_distance_m", 0.06)),
                sound_speed=float(dir_cfg.get("sound_speed", 343.0)),
            )
            samplerate = int(self.cfg.get("audio", {}).get("samplerate", 16000))
            self._direction = DirectionEstimator(sample_rate=samplerate, geometry=geom)
        else:
            self._direction = None
        self._last_angle = None
        self._last_angle_ts = 0.0

        pt_cfg = self.cfg.get("pan_tilt", {})
        self._pan = PanTiltController(pt_cfg, sender=self._send_pan)
        self._tracking = False
        self._stt_suppressed = False
        self._stt_suppress_lock = Lock()
        self._stt_suppressed_until = 0.0
        self._head_arbiter = None
        
        self._stream_iter = None

    @property
    def capture(self) -> Any:
        if hasattr(self, "_audio_router") and self._audio_router:
            return self._audio_router.get_capture()
        return None

    def set_default_callback(self, cb: Optional[Callable[[RecognitionResult], None]]) -> None:
        with self._result_lock:
            self._default_result_cb = cb
            if self._on_result_cb is None:
                self._on_result_cb = cb

    def set_voice_listener(self, listener: Optional[Callable[[bool], None]]) -> None:
        """`listener(True)` when somebody begins to talk, `listener(False)` when it turned out to be nothing."""
        self._voice_listener = listener

    def is_held_back(self, text: str) -> bool:
        """Before the wake word, and while the robot talks, nothing counts but the word that must stop it."""
        if self.ears.called:
            return False
        return (self.ears.needs_wakeword or self.is_stt_suppressed()) and not is_urgent(text)

    def _is_for_me(self, text: str) -> bool:
        """Whether a finished sentence is answered. The first one after the wake word is, and ends the listening."""
        if self.ears.called:
            if is_wakeword_echo_transcript(text, wakeword=self._last_wakeword_label, recent_wakeword=True):
                self._on_called()
                return False
            self.ears.understood()
            return True
        if self.is_held_back(text):
            return False
        if self.ears.needs_wakeword and self.on_stop_word is not None:
            self.on_stop_word(text)  # obeyed, not answered: nobody called the robot
            return False
        return True

    def set_stt_suppressed(self, suppressed: bool, ttl_s: float = 15.0) -> None:
        if suppressed and self.ears.called:
            return  # the robot was told to be quiet and listen; what an old answer still sends is not played
        with self._stt_suppress_lock:
            self._stt_suppressed = bool(suppressed)
            if suppressed:
                self._stt_suppressed_until = time.time() + float(ttl_s)
            else:
                self._stt_suppressed_until = 0.0

    def is_stt_suppressed(self) -> bool:
        with self._stt_suppress_lock:
            if not self._stt_suppressed:
                return False
            if self._stt_suppressed_until > 0.0 and time.time() >= self._stt_suppressed_until:
                self._stt_suppressed = False
                self._stt_suppressed_until = 0.0
                return False
            return True

    def suppress_remaining_s(self) -> float:
        with self._stt_suppress_lock:
            if not self._stt_suppressed:
                return 0.0
            if self._stt_suppressed_until <= 0.0:
                return 0.0
            rem = float(self._stt_suppressed_until) - time.time()
            if rem <= 0.0:
                self._stt_suppressed = False
                self._stt_suppressed_until = 0.0
                return 0.0
            return round(rem, 2)

    def mic_metrics(self) -> dict:
        rms = round(float(getattr(self, "_last_audio_level", 0.0) or 0.0), 5)
        rms_l = rms
        rms_r = rms
        cap = self.capture
        if cap is not None and hasattr(cap, "get_rms_levels"):
            try:
                l_val, r_val = cap.get_rms_levels()
                rms_l = round(float(l_val), 5)
                rms_r = round(float(r_val), 5)
            except Exception:
                pass
        return {"rms": rms, "rms_left": rms_l, "rms_right": rms_r}

    def on_wakeword_triggered(self, wakeword: str = "", heard_at: float = 0.0) -> None:
        """Forget what was said before the wake word, which ended at `heard_at`, and listen to what follows it."""
        heard_at = heard_at or time.time()
        if wakeword:
            self._last_wakeword_label = str(wakeword).strip()
        self.clear_utterance_buffer()
        self._on_called()
        self._called_at = heard_at

    def _on_called(self) -> None:
        self._last_wakeword_ts = time.monotonic()
        self.set_stt_suppressed(False)
        self.ears.call()

    def was_wakeword_triggered_recently(self, window_s: float = 3.5) -> bool:
        ts = float(getattr(self, "_last_wakeword_ts", 0.0) or 0.0)
        return ts > 0.0 and (time.monotonic() - ts) <= max(0.0, float(window_s))

    def filter_wakeword_transcript(self, text: str, language: str = "") -> tuple[str, str]:
        """Drop pure wakeword/phonetic echoes and strip leading wakeword prefixes."""
        cleaned = str(text or "").strip()
        if not cleaned:
            return "", str(language or self.source_language or self._default_language or "tr")

        recent = self.was_wakeword_triggered_recently(window_s=3.5)
        wake_label = str(getattr(self, "_last_wakeword_label", "") or "")
        if is_wakeword_echo_transcript(cleaned, wakeword=wake_label, recent_wakeword=recent):
            self.clear_utterance_buffer()
            return "", str(language or self.source_language or self._default_language or "tr")

        stripped = strip_wakeword_prefix(cleaned, include_phonetic=recent and not names_a_topic(cleaned))
        if not stripped:
            self.clear_utterance_buffer()
            return "", str(language or self.source_language or self._default_language or "tr")

        out_lang = str(language or self.source_language or self._default_language or "tr")
        if stripped != cleaned:
            try:
                from modules.voice.speak.services.lang_detect import detect_text_language

                out_lang = detect_text_language(
                    stripped,
                    default=self._default_language or out_lang or "tr",
                )
            except Exception:
                pass
        return stripped, out_lang

    def _on_turn_cue(self, cue_info: dict[str, Any]) -> None:
        cue = str(cue_info.get("suggested_cue") or "")
        logger.debug("Turn-taking cue emitted: %s", cue)
        if not self.ears.open:
            return  # the robot is not meant, and does not look as if it listened
        if cue in {"speech_started", "speech_dropped"}:
            started = cue == "speech_started"
            self.ears.voice(started)
            if self._voice_listener is not None and not (started and self.is_stt_suppressed()):
                self._voice_listener(started)
        elif cue == "head_tilt_listening" and hasattr(self._head_arbiter, "move"):
            # The board may answer slowly and the microphone must not wait for it.
            threading.Thread(target=self._nod_go_on, name="speech-nod", daemon=True).start()

    def _nod_go_on(self) -> None:
        """A small tilt where the head already looks: the robot saw that the sentence is not finished."""
        try:
            at = getattr(self._head_arbiter, "current_position", None) or {}
            self._head_arbiter.move(
                pan=float(at.get("pan", 90.0)),
                tilt=float(at.get("tilt", 90.0)) + 4.0,
                source="speech_turn_cue",
                priority=35,
            )
        except Exception as exc:
            logger.debug("nod skipped: %s", exc)

    def attach_speak_service(self, speak_service: Any) -> bool:
        """Automatically bridge SpeakService playback state to SoftwareEchoGate."""
        register = getattr(speak_service, "register_playback_listener", None)
        if not callable(register):
            return False
        register(lambda active, rms=1200.0: self.set_tts_playback_state(active, estimated_rms=rms))
        return True

    def stt_status(self) -> dict:
        primary = self.recognizer.status() if self.recognizer is not None else {"ok": False, "error": "recognizer missing"}
        languages: dict[str, dict] = {}
        rec_cfg = self.cfg.get("recognition", {}) if isinstance(self.cfg.get("recognition", {}), dict) else {}
        language_models = rec_cfg.get("language_models") if isinstance(rec_cfg.get("language_models"), dict) else {}
        primary_lang = str(primary.get("language") or rec_cfg.get("language") or self.source_language or "tr").split("-", 1)[0].lower()
        languages[primary_lang] = primary
        for lang, recognizer in self._extra_recognizers.items():
            try:
                languages[str(lang).split("-", 1)[0].lower()] = recognizer.status()
            except Exception as exc:
                languages[str(lang).split("-", 1)[0].lower()] = {"ok": False, "error": str(exc)}
        for lang in language_models.keys():
            key = str(lang).split("-", 1)[0].lower()
            if key in languages:
                continue
            cfg = copy.deepcopy(rec_cfg)
            cfg["language"] = lang
            cfg["channels"] = 1
            cfg.pop("model_path", None)
            try:
                languages[key] = Recognizer(cfg).status()
            except Exception as exc:
                languages[key] = {"ok": False, "language": key, "error": str(exc)}
        ready_languages = [k for k, st in languages.items() if st.get("ok")]
        missing_languages = [k for k, st in languages.items() if not st.get("ok")]
        available = bool(primary.get("ok"))
        return {
            "available": available,
            "model_ready": available,
            "listening": self.listening,
            "suppressed": self.is_stt_suppressed(),
            "waiting_for_wakeword": not self.ears.open,
            "primary_language": primary_lang,
            "default_language": self._default_language,
            "auto_language": bool(self._auto_language),
            "auto_switch_model": bool(self._auto_switch_model),
            "primary": primary,
            "languages": languages,
            "ready_languages": ready_languages,
            "missing_languages": missing_languages,
            "reason": "ready" if available else (primary.get("error") or "speech_recognition backend unavailable"),
        }

    def start(self, on_result: Optional[Callable[[RecognitionResult], None]] = None) -> None:
        with self._listen_lock:
            if self._listening:
                return
            self._listening = True
        if on_result is not None:
            with self._result_lock:
                self._on_result_cb = on_result
        elif self._on_result_cb is None and self._default_result_cb is not None:
            with self._result_lock:
                self._on_result_cb = self._default_result_cb
        self._stop_event.clear()
        try:
            stt_status = self.stt_status()
            if not stt_status.get("available"):
                logger.warning(
                    "speech stt unavailable: primary_language=%s reason=%s",
                    stt_status.get("primary_language"),
                    stt_status.get("reason"),
                )
                return

            capture = self._audio_router.get_capture()
            if capture is None:
                raise RuntimeError("audio router capture not running")
            self._stream_iter = iter(capture.stream(stop_event=self._stop_event))

            for result in self.recognizer.run(self._direction_wrapper(self._stream_iter)):
                if self._stop_event.is_set():
                    break
                if not self._is_for_me(result.text):
                    self.clear_utterance_buffer()
                    self._on_turn_cue({"suggested_cue": "speech_dropped"})
                    continue
                self.last_result = {
                    "text": result.text,
                    "final": result.is_final,
                    "confidence": result.confidence,
                    "language": result.language,
                    "ts": result.ended_at or time.time(),
                }
                if result.pcm:  # the buffer already holds the sound that came after this sentence
                    self._utterance_pcm = bytearray(result.pcm)
                if not self._hand_over(result):
                    self.clear_utterance_buffer()
                if self._stop_event.is_set():
                    break
        except Exception as exc:
            logger.warning("speech degraded: recognizer stopped (%s)", exc)
        finally:
            it = self._stream_iter
            self._stream_iter = None
            if hasattr(it, "close"):
                try:
                    it.close()  # type: ignore[misc]
                except Exception:
                    pass
            with self._listen_lock:
                self._listening = False

    def _show_partial(self, result: RecognitionResult) -> None:
        if self.ears.open and not self.is_held_back(result.text):
            self._hand_over(result)

    def _hand_over(self, result: RecognitionResult) -> bool:
        with self._result_lock:
            cb = self._on_result_cb or self._default_result_cb
        if cb is None:
            return False
        cb(result)
        return True

    def finalize_stt(
        self,
        text: str,
        language: Optional[str] = None,
        already_transcribed: bool = False,
    ) -> tuple[str, str]:
        pcm = bytes(self._utterance_pcm)
        self.clear_utterance_buffer()
        self.last_voice_speaker = compute_voice_speaker_hint(pcm)

        cleaned = str(text or "").strip()
        if already_transcribed and cleaned:
            resolved_lang = (
                str(language or "").split("-", 1)[0].strip().lower()
                or self.source_language
                or self._default_language
            )
            self.source_language = resolved_lang
            return cleaned, resolved_lang

        if len(pcm) >= 1600:
            try:
                from modules.voice.speech.services.online_stt import transcribe_google_multilang
                candidate_langs = ["tr", "en"]
                rec_cfg = self.cfg.get("recognition", {}) or {}
                configured_langs = rec_cfg.get("dual_decode_languages")
                if isinstance(configured_langs, list) and configured_langs:
                    candidate_langs = [str(l).split("-")[0].lower() for l in configured_langs if l]

                cloud_text, detected_lang = transcribe_google_multilang(
                    pcm,
                    samplerate=16000,
                    languages=candidate_langs,
                    default_lang=self._default_language,
                )
                if cloud_text:
                    self.source_language = detected_lang
                    return cloud_text, detected_lang
            except Exception as exc:
                logger.debug("Online Google STT transcription error: %s", exc)

        return cleaned, self.source_language or self._default_language

    def start_background(self, on_result: Optional[Callable[[RecognitionResult], None]] = None) -> None:
        if on_result is not None:
            with self._result_lock:
                self._on_result_cb = on_result
        elif self._on_result_cb is None and self._default_result_cb is not None:
            with self._result_lock:
                self._on_result_cb = self._default_result_cb
        with self._listen_lock:
            if self._listening and self._thread is not None and self._thread.is_alive():
                return
            t = threading.Thread(target=self.start, kwargs={"on_result": on_result or self._default_result_cb}, daemon=True)
            self._thread = t
        t.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._listen_lock:
            it = self._stream_iter
            self._stream_iter = None
            self._listening = False
            thr = self._thread
            self._thread = None
        if thr is not None and thr is not threading.current_thread() and thr.is_alive():
            thr.join(timeout=1.5)
        if (thr is None or not thr.is_alive()) and hasattr(it, "close"):
            try:
                it.close()  # type: ignore[misc]
            except Exception:
                pass

    def listen_once(self, timeout_sec: float = 5.0) -> Optional[RecognitionResult]:
        res: Optional[RecognitionResult] = None
        def _cb(r: RecognitionResult):
            nonlocal res
            if r.is_final and not res:
                res = r
                self.stop()
        self.start_background(on_result=_cb)
        self._stop_event.wait(timeout=timeout_sec)
        return res

    @property
    def last_angle(self) -> float | None:
        return self._last_angle

    @property
    def last_angle_ts(self) -> float:
        return float(getattr(self, "_last_angle_ts", 0.0) or 0.0)

    @property
    def listening(self) -> bool:
        with self._listen_lock:
            return self._listening


def create_app(config_path: str | None = None) -> FastAPI:
    service = SpeechService(config_path)
    app = FastAPI()
    from modules.voice.speech.api import get_router
    app.include_router(get_router(service))
    return app


def main():
    parser = argparse.ArgumentParser(description="Speech input service")
    parser.add_argument("--config", type=str, default=None, help="Path to config.yml")
    parser.add_argument("--listen-once", action="store_true", help="Listen once and print the result")
    parser.add_argument("--api", action="store_true", help="Run FastAPI server using config server.host/port")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)

    if args.api:
        import uvicorn  # type: ignore
        cfg = apply_bind_host(load_config(args.config), "SPEECH_HOST")
        host = str(cfg.get("server", {}).get("host", "127.0.0.1"))
        port = int(cfg.get("server", {}).get("port", 8082))
        uvicorn.run(create_app(args.config), host=host, port=port, log_config=None)
        return

    service = SpeechService(args.config)
    if args.listen_once:
        result = service.listen_once()
        print(result)
    else:
        def printer(r: RecognitionResult):
            logger.info("%s", r)
        service.start(on_result=printer)


if __name__ == "__main__":
    main()
