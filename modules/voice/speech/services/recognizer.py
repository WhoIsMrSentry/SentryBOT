from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, Iterator, Optional

import numpy as np

from modules.voice.speech.services.caller import Caller, CallerConfig
from modules.voice.speech.services.listening import Listening, ListeningConfig
from modules.voice.speech.services.local_stt import LANGUAGE as LOCAL_LANGUAGE, LocalConfig, LocalStt, LocalText
from modules.voice.speech.services.turn_taking import DynamicTurnTakingEngine
from modules.voice.speech.services.turn_text import is_urgent
from modules.voice.speech.services.names import Names
from modules.voice.speech.services.second_opinion import SecondOpinion
from modules.voice.speech.services.voice_activity import VoiceActivity
from modules.voice.speech.services.wake_phrase import after_the_wakeword, without_the_tail, without_the_wakeword

logger = logging.getLogger("speech.recognizer")

try:
    import speech_recognition as sr
except ImportError:
    sr = None  # type: ignore


@dataclass
class RecognitionResult:
    text: str
    is_final: bool
    confidence: Optional[float] = None
    language: Optional[str] = None
    ended_at: float = 0.0  # wall time at which the speaker fell silent
    pcm: bytes = b""  # the sound this text was read from


@dataclass
class RecognizerConfig:
    language: str = "tr"
    samplerate: int = 16000
    channels: int = 1
    silence_threshold: float = 130.0
    dual_decode_languages: tuple[str, ...] = ("tr", "en")
    second_language_grace_s: float = 0.4

# The local model drops an "h" and guesses at the word before: "hemen dur" comes out as "emen dur", "temel dur",
# and "robot dur" as "robottur".
_STOP = re.compile(r"(?:\w+ ){0,2}d[uü]r|robot[td]ur")


def _section(cfg: Dict[str, Any], key: str) -> Dict[str, Any]:
    value = cfg.get(key)
    return value if isinstance(value, dict) else {}


def _languages(cfg: Dict[str, Any]) -> tuple[str, ...]:
    raw = cfg.get("dual_decode_languages")
    names = [str(x).split("-", 1)[0].lower() for x in raw if str(x).strip()] if isinstance(raw, (list, tuple)) else []
    return tuple(names) or ("tr", "en")


class Recognizer:
    """Finds sentences in a stream of sound and turns them into text: with the local model when that is sure of
    what it heard, else with the online service, and with the local one again when the network has no answer."""

    def __init__(
        self,
        cfg: Optional[Dict[str, Any]] = None,
        *,
        on_turn_cue: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_partial: Optional[Callable[[RecognitionResult], None]] = None,
        should_suppress_speech_fn: Optional[Callable[[], bool]] = None,
        is_addressed: Callable[[], bool] = lambda: True,
        on_called: Optional[Callable[[], None]] = None,
    ):
        """`is_addressed` tells whether what is said now is meant for the robot. If not, nothing is sent to the
        network, and `on_called` is told when the text begins with the wake word all the same."""
        cfg = cfg or {}
        self.cfg = RecognizerConfig(
            language=str(cfg.get("language") or cfg.get("source_language") or "tr"),
            samplerate=int(cfg.get("samplerate", 16000)),
            channels=max(1, int(cfg.get("channels", 1))),
            silence_threshold=float(cfg.get("silence_threshold", 130.0)),
            dual_decode_languages=_languages(cfg),
            second_language_grace_s=float(cfg.get("second_language_grace_s", 0.4)),
        )
        turn = _section(cfg, "turn")
        self._listening_cfg = ListeningConfig(
            samplerate=self.cfg.samplerate,
            notice_after_s=max(0.0, float(cfg.get("min_speech_sec", 0.15))),
            min_utterance_s=float(cfg.get("min_utterance_sec", 0.5)),
            max_utterance_s=float(cfg.get("max_utterance_sec", 15.0)),
            complete_pause_s=float(turn.get("complete_pause_s", 0.6)),
            unfinished_pause_s=float(turn.get("unfinished_pause_s", 1.4)),
            same_words_s=float(turn.get("same_words_s", 1.2)),
            first_look_s=float(turn.get("first_look_s", 2.5)),
        )
        self._vad_cfg = _section(cfg, "vad")
        self.local = LocalStt(LocalConfig.read(cfg.get("local")), language=self.cfg.language)
        self._online_rests_until = 0.0
        self._sr_recognizer = sr.Recognizer() if sr is not None else None
        if self._sr_recognizer is not None and getattr(self._sr_recognizer, "operation_timeout", None) is None:
            self._sr_recognizer.operation_timeout = 6.0
        self._on_turn_cue = on_turn_cue
        self._on_partial = on_partial
        self._should_suppress_speech_fn = should_suppress_speech_fn
        self._is_addressed, self._on_called = is_addressed, on_called
        self._names = Names(cfg.get("misheard_names"), cfg.get("misheard_beside"))
        self._begins_with_wakeword = False  # the sentence being heard, wake word included
        self._reset_event = threading.Event()
        self._pending_drop_sec = 0.0
        self._called_ago_s: Optional[float] = None
        self.caller = Caller(CallerConfig.read(cfg.get("caller")))
        self.voice_detector = ""  # known once it listens: silero or energy
        # Its "turn completed" only means "quiet long enough to look at the words"; the words decide.
        self._turn_engine = DynamicTurnTakingEngine(
            min_speech_duration_s=self._listening_cfg.notice_after_s,
            end_of_turn_silence_s=max(0.2, float(self._vad_cfg.get("hangover_ms", 300)) / 1000.0),
            max_turn_timeout_s=max(2.0, self._listening_cfg.max_utterance_s),
        )

    def request_reset(self, *, drop_sec: float = 0.18, called_ago_s: Optional[float] = None) -> None:
        """Clear any buffered pre-wakeword audio on the next capture frame. `called_ago_s`: how much of the sound
        given so far came after the wake word."""
        self._pending_drop_sec = max(0.0, float(drop_sec))
        self._called_ago_s = called_ago_s
        self._reset_event.set()

    def status(self) -> dict[str, Any]:
        """Check speech recognition backend readiness."""
        sr_available = sr is not None
        ready = sr_available or not self.local.problem
        return {
            "ok": ready,
            "engine": "speech_recognition",
            "language": self.cfg.language,
            "sr_available": sr_available,
            "local": self.local.state(),
            "voice_detector": self.voice_detector,
            "error": "" if ready else "speech_recognition package unavailable",
        }

    def is_available(self) -> bool:
        return bool(self.status().get("ok"))

    def _ensure_model(self) -> None:
        if sr is None and self.local.problem:
            raise RuntimeError(
                "SpeechRecognition is not available. Install with 'pip install SpeechRecognition'."
            )

    def _understand(self, pcm: bytes, heard: "Optional[Future[LocalText]]") -> tuple[str, str]:
        if not self._is_addressed():
            text = self._overhear(heard)
            if text is not None:
                return text, LOCAL_LANGUAGE
        text, language = self._read(pcm, heard)
        if self._begins_with_wakeword:
            return without_the_wakeword(text), language
        return (without_the_tail(text) if language == LOCAL_LANGUAGE else text), language

    def _overhear(self, heard: "Optional[Future[LocalText]]") -> Optional[str]:
        """Nobody called the robot, so the sound stays here and most of it is no text at all. Only the stop word
        counts, and a wake word that the detector missed: then the answer is None, and the sentence is read."""
        text = self._own_text(heard, self.local.cfg.online_patience_s).text
        if _STOP.fullmatch(text) or is_urgent(text):
            return "dur" if _STOP.fullmatch(text) else text
        command = after_the_wakeword(text)
        if command is None or self._on_called is None:
            logger.debug("Not meant for the robot, %d letters", len(text))
            return ""
        logger.info("The wake word was missed by the detector but is in the text: %r", text)
        self._begins_with_wakeword = True
        self._on_called()
        return None if command else ""

    def _read(self, pcm: bytes, heard: "Optional[Future[LocalText]]") -> tuple[str, str]:
        logger.info("Transcribing captured speech (~%.1fs)...", len(pcm) / (2.0 * self.cfg.samplerate))
        cfg = self.local.cfg
        own = self._own_text(heard, cfg.head_start_s)
        if _STOP.fullmatch(own.text):
            return "dur", LOCAL_LANGUAGE
        if own.confidence >= cfg.sure or is_urgent(own.text):
            return own.text, LOCAL_LANGUAGE
        usable = own.confidence >= cfg.usable
        if usable and time.monotonic() < self._online_rests_until:
            return own.text, LOCAL_LANGUAGE
        text, language = self._online_text(pcm, cfg.online_patience_s if usable else None, heard)
        if text:
            return text, language
        own = self._own_text(heard, cfg.online_patience_s)
        return (own.text, LOCAL_LANGUAGE) if own.confidence >= cfg.usable else ("", language)

    @staticmethod
    def _own_text(heard: "Optional[Future[LocalText]]", wait_s: float) -> LocalText:
        try:
            return heard.result(timeout=wait_s) if heard is not None else LocalText()
        except Exception as exc:
            logger.debug("local text not there: %r", exc)
            return LocalText()

    def _online_text(
        self, pcm: bytes, patience_s: Optional[float], heard: "Optional[Future[LocalText]]"
    ) -> tuple[str, str]:
        extra: Dict[str, Any] = {}
        if heard is not None:
            extra["opinion"] = SecondOpinion(lambda: self._own_text(heard, 0.0), self.local.cfg)
        if patience_s is None:
            return self.recognize_pcm(pcm, **extra)
        began = time.monotonic()
        text, language = self.recognize_pcm(pcm, timeout_s=patience_s, **extra)
        if not text and time.monotonic() - began >= 0.9 * patience_s:
            logger.info("Online recognition is too slow; the local text is used for %.0fs", self.local.cfg.online_rest_s)
            self._online_rests_until = time.monotonic() + self.local.cfg.online_rest_s
        return text, language

    def recognize_pcm(
        self, pcm: bytes, timeout_s: float = 7.5, opinion: Optional[SecondOpinion] = None
    ) -> tuple[str, str]:
        """Transcribe a mono PCM16 utterance online. Returns (text, lang)."""
        if not pcm or len(pcm) < 1600:
            return "", self.cfg.language
        from modules.voice.speech.services.online_stt import transcribe_google_multilang

        langs = [self.cfg.language] + [l for l in self.cfg.dual_decode_languages if l != self.cfg.language]
        text, lang = transcribe_google_multilang(
            pcm,
            samplerate=self.cfg.samplerate,
            languages=langs,
            default_lang=self.cfg.language,
            timeout_s=timeout_s,
            grace_s=self.cfg.second_language_grace_s,
            opinion=opinion,
        )
        return text, lang

    def run(self, stream: Iterable[bytes]) -> Iterator[RecognitionResult]:
        """Read sound frames and yield finished sentences; the microphone is never kept waiting for a text."""
        self._ensure_model()
        voice = VoiceActivity(self._vad_cfg, samplerate=self.cfg.samplerate, threshold=self.cfg.silence_threshold)
        self.voice_detector = voice.engine
        logger.info("Listening; voices are told apart by %s", voice.engine)
        turns = self._turn_engine
        turns.min_speech_duration_s = voice.shortest_speech_s(turns.min_speech_duration_s)
        self.local.prepare()
        session = Listening(
            self._listening_cfg,
            turns,
            self._understand,
            cue=self._cue,
            on_partial=self._partial,
            open_reader=self.local.open,
            caller=self.caller,
        )
        try:
            for chunk in stream:
                samples = self._mono(chunk)
                if not samples.size:
                    continue
                if self._reset_event.is_set():
                    self._reset_event.clear()
                    self._begins_with_wakeword = False
                    if self._called_ago_s is not None:
                        self.caller.call(self._called_ago_s)
                    session.start_over(self._pending_drop_sec)
                elif self.caller.called and not self._is_addressed():
                    self.caller.leave()
                loudness = float(np.mean(np.abs(samples.astype(np.int32))))
                echo = self._hears_itself()
                session.hear(samples.tobytes(), loudness, voice.hears_voice(samples, loudness) and not echo, echo)
                yield from map(self._result, session.sentences())
            yield from map(self._result, session.finish())
        finally:
            session.close()

    def _mono(self, chunk: bytes) -> np.ndarray:
        samples = np.frombuffer(chunk[: len(chunk) - len(chunk) % 2], dtype="<i2")
        if self.cfg.channels == 2 and samples.size % 2 == 0:
            return samples.reshape(-1, 2).mean(axis=1).astype("<i2")
        return samples

    def _hears_itself(self) -> bool:
        if self._should_suppress_speech_fn is None:
            return False
        try:
            return bool(self._should_suppress_speech_fn())
        except Exception:
            return False

    def _cue(self, cue: Dict[str, Any]) -> None:
        if self._on_turn_cue is None:
            return
        try:
            self._on_turn_cue(cue)
        except Exception as exc:
            logger.debug("turn cue failed: %s", exc)

    def _partial(self, text: str, language: str) -> None:
        if self._on_partial is None:
            return
        try:
            self._on_partial(RecognitionResult(text=self._names.restore(text), is_final=False, language=language))
        except Exception as exc:
            logger.debug("partial text not shown: %s", exc)

    def _result(self, sentence: Any) -> RecognitionResult:
        self._begins_with_wakeword = False
        self.caller.leave()
        return RecognitionResult(
            text=self._names.restore(sentence.text),
            is_final=True,
            confidence=0.9,
            language=sentence.language,
            ended_at=sentence.ended_at,
            pcm=sentence.pcm,
        )

    def finalize(self) -> Optional[RecognitionResult]:
        return None
