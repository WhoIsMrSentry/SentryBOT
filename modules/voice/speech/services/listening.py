"""One listening session: frames of sound go in, finished sentences come out.

A short silence starts a guess: the sentence so far is transcribed on another thread while the microphone
is still being read. The words then decide how much longer the silence must last. "dur" ends at once, a
finished sentence soon, "yarın hava güzel olursa ve" gets time to think. Speech that goes on throws the
guess away and stays the same sentence. A slow network never stops the ears: the sentence is put aside
and delivered, in order, when its text arrives. In a room where a television keeps talking there is no silence;
then the sentence is over when the caller stops (`caller.py`), or, if the caller is no louder than the others,
when more sound brings no more words (`_Words`).
"""
from __future__ import annotations

import logging
import re
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Deque, Dict, Iterator, List, Optional, Protocol

from modules.voice.speech.services.caller import Caller
from modules.voice.speech.services.turn_taking import DynamicTurnTakingEngine
from modules.voice.speech.services.turn_text import COMPLETE, UNFINISHED, URGENT, sentence_state

logger = logging.getLogger("speech.recognizer")

_PREROLL_S = 0.35  # sound kept from before the first loud frame, so the first letter is not lost
_BEFORE_CALLER_S = 1.0  # kept from before the caller got loud: many a first word is a quiet one
_WORKERS = 4


@dataclass
class ListeningConfig:
    samplerate: int = 16000
    notice_after_s: float = 0.15  # this much voice, and the robot shows that it listens
    min_utterance_s: float = 0.5
    max_utterance_s: float = 15.0
    complete_pause_s: float = 0.6
    unfinished_pause_s: float = 1.4
    same_words_s: float = 1.2  # this much more sound without a new word: over, whatever still talks; 0: off
    first_look_s: float = 2.5  # where others keep talking, the words are looked up after this long without a pause


@dataclass
class Sentence:
    """A finished sentence. `ended_at` is the wall time at which the speaker fell silent."""

    text: str
    language: str
    ended_at: float
    pcm: bytes


@dataclass
class _Guess:
    pcm: bytes
    text: str = ""
    language: str = ""
    state: str = COMPLETE


@dataclass
class _Look:
    """The words up to a moment of the sentence, asked for while the sound went on."""

    guess: "Future[_Guess]"
    at: float  # on the clock of the sound
    voice_at: float  # when a voice was last heard by then


class _Words:
    """Follows the words of a sentence whose end nobody can hear."""

    def __init__(self) -> None:
        self._looks: Deque[_Look] = deque()
        self._known: Optional[_Look] = None  # the first look that had the words we know
        self._last_at: Optional[float] = None
        self._read_until = 0.0

    @property
    def is_waiting(self) -> bool:
        return bool(self._looks)

    def since_last(self, clock: float) -> Optional[float]:
        """Seconds of sound since the last look; None before the first."""
        return None if self._last_at is None else clock - self._last_at

    def add(self, look: _Look) -> None:
        self._looks.append(look)
        self._last_at = look.at

    def _read_answers(self) -> None:
        while self._looks and self._looks[0].guess.done():
            look = self._looks.popleft()
            text = look.guess.result().text
            if text and (self._known is None or _words(text) != _words(self._known.guess.result().text)):
                self._known = look
            # No text at all is no new word either: too much noise by now, and the words from before still stand.
            self._read_until = look.at

    def over(self, patience: Callable[[_Guess], float]) -> Optional[_Look]:
        """The look that had all the words already, once `patience` seconds of sound brought no new one."""
        self._read_answers()
        known = self._known
        return known if known is not None and self._read_until - known.at >= patience(known.guess.result()) else None

    def understood(self) -> _Guess:
        """The words so far."""
        self._read_answers()
        return self._known.guess.result() if self._known is not None else _Guess(b"")


def _words(text: str) -> List[str]:
    return re.findall(r"\w+", text.casefold())


class Reader(Protocol):
    """Reads along while a sentence is being spoken."""

    def feed(self, pcm: bytes, samplerate: int) -> None: ...

    def text(self) -> Future: ...


def load_language_tools() -> None:
    """Loading these takes about a second; do it before the first sentence has to wait for it."""
    from modules.voice.speech.services.stt_language import is_clearly

    is_clearly("bugün hava nasıl olacak", "tr")
    sentence_state("merhaba")


class _Utterance:
    def __init__(self, preroll: bytes = b"") -> None:
        self.pcm = bytearray(preroll)
        self.voiced_s = 0.0
        self.last_voice_at = 0.0
        self.noticed = False  # the robot showed that it is listening
        self.encouraged = False  # the robot showed that it is still waiting
        self.guess: Optional[Future] = None
        self.asked_at = 0.0
        self.shown: Optional[Future] = None
        self.words = _Words()
        self._reader: Optional[Reader] = None
        self._read = 0  # bytes the reader already got

    def read_along(self, open_reader: Callable[[], Optional[Reader]], samplerate: int) -> Optional[Reader]:
        """Give the reader what it has not heard yet. One that is not ready is asked for again next time."""
        self._reader = self._reader or open_reader()
        if self._reader is not None and self._read < len(self.pcm):
            self._reader.feed(bytes(self.pcm[self._read:]), samplerate)
            self._read = len(self.pcm)
        return self._reader

    def keep_last(self, size: int) -> None:
        """What was said before that came from somebody else."""
        if len(self.pcm) > size:
            del self.pcm[:-size]
            self._reader, self._read = None, 0
            self.words = _Words()

    def forget_guess(self) -> None:
        if self.guess is not None:
            self.guess.cancel()
            self.guess = None

    def talk_goes_on(self) -> None:
        """The silence was none, but the words up to it are worth knowing."""
        if self.guess is not None:
            self.words.add(_Look(self.guess, self.asked_at, self.last_voice_at))
            self.guess = None


class Listening:
    def __init__(
        self,
        cfg: ListeningConfig,
        turns: DynamicTurnTakingEngine,
        transcribe: Callable[[bytes, Optional[Future]], tuple[str, str]],
        *,
        cue: Callable[[Dict[str, Any]], None],
        on_partial: Callable[[str, str], None],
        open_reader: Callable[[], Optional[Reader]] = lambda: None,
        caller: Optional[Caller] = None,
    ) -> None:
        self.cfg, self.turns = cfg, turns
        self._caller = caller or Caller()
        self._transcribe, self._cue, self._on_partial = transcribe, cue, on_partial
        self._open_reader = open_reader
        self._bytes_per_s = max(1, cfg.samplerate * 2)
        self._preroll = int(_PREROLL_S * self._bytes_per_s)
        self._pool = ThreadPoolExecutor(max_workers=_WORKERS, thread_name_prefix="speech-to-text")
        self._closed: Deque[_Utterance] = deque()
        self._now = _Utterance()
        self._ignore_until = 0.0
        self.clock = 0.0  # seconds of sound heard so far
        turns.start_listening(current_time_s=0.0)
        self._pool.submit(load_language_tools)

    # -- sound in ---------------------------------------------------------
    def start_over(self, drop_s: float) -> None:
        """Forget the sentence being heard and the next `drop_s` seconds of sound."""
        if self._now.noticed:
            self._cue({"suggested_cue": "speech_dropped"})
        self._begin(b"")
        self._ignore_until = self.clock + max(0.0, drop_s)

    def hear(self, pcm: bytes, loudness: float, voice: bool, echo: bool) -> None:
        seconds = max(0.005, len(pcm) / self._bytes_per_s)
        self.clock += seconds
        knew_the_caller = self._caller.is_known
        voice = self._caller.is_talking(loudness, seconds, voice, echo)
        if self.clock <= self._ignore_until + 1e-6:
            return
        turn = self.turns.process_vad_frame(is_speech=voice, current_time_s=self.clock, energy_rms=loudness)
        if turn.get("suggested_cue"):
            self._cue(turn)
        now = self._now
        if turn.get("aborted_noise"):
            self._give_up(now)
            return
        if echo and not now.voiced_s:
            return
        now.pcm.extend(pcm)
        if self._caller.is_known and not knew_the_caller:
            now.keep_last(2 * int((self._caller.talks_for_s + _BEFORE_CALLER_S) * self._bytes_per_s / 2))
        if voice:
            self._note_voice(now, len(pcm) / self._bytes_per_s)
        elif not now.voiced_s:
            del now.pcm[: -self._preroll]
            return
        if now.noticed:
            now.read_along(self._open_reader, self.cfg.samplerate)
        longest_s = min(self.cfg.max_utterance_s, self._caller.longest_s or self.cfg.max_utterance_s)
        if len(now.pcm) >= longest_s * self._bytes_per_s:
            self._give_up(now) if self._caller.is_silent else self._close(now)
        elif voice and self._no_new_words(now):
            self._close(now)
        elif turn.get("turn_completed") and len(now.pcm) >= self.cfg.min_utterance_s * self._bytes_per_s:
            self._consider_the_end(now)

    def _note_voice(self, now: _Utterance, seconds: float) -> None:
        now.voiced_s += seconds
        now.talk_goes_on() if self._looks_while_it_goes_on else now.forget_guess()
        now.last_voice_at = self.clock
        if not now.noticed and now.voiced_s >= self.cfg.notice_after_s - 1e-6:
            now.noticed = True
            self._cue({"suggested_cue": "speech_started"})

    # -- is the sentence over? --------------------------------------------
    @property
    def _looks_while_it_goes_on(self) -> bool:
        """Only for the sentence after the wake word: what others say to each other has no end to be found."""
        return self.cfg.same_words_s > 0 and self._caller.called and not self._caller.is_silent

    def _no_new_words(self, now: _Utterance) -> bool:
        if not self._looks_while_it_goes_on:
            return False
        over = now.words.over(self._sound_without_words)
        if over is not None:
            logger.info("No new word although the sound goes on: the sentence is over")
            now.guess, now.last_voice_at = over.guess, over.voice_at
            return True
        since = now.words.since_last(self.clock)
        if since is None:  # not one pause so far
            due = self._caller.longest_s is not None and now.voiced_s >= self.cfg.first_look_s
        else:
            due = since >= self.cfg.same_words_s
        if due and not now.words.is_waiting:
            now.words.add(_Look(self._ask(now), self.clock, self.clock))
        return False

    def _sound_without_words(self, guess: _Guess) -> float:
        """As with silence: a stop word needs none, a sentence that leads on needs more. So does one in a room where
        nobody else was heard before: the sound may be the caller, thinking ("ııı")."""
        if guess.state == URGENT:
            return 0.0
        may_go_on = guess.state == UNFINISHED or self._caller.longest_s is None
        return self.cfg.same_words_s + (self.cfg.unfinished_pause_s - self.cfg.complete_pause_s) * may_go_on

    def _consider_the_end(self, now: _Utterance) -> None:
        quiet_s = self.clock - now.last_voice_at
        if now.guess is None:
            now.guess, now.asked_at = self._ask(now), self.clock
        if not now.guess.done():
            if quiet_s >= self.cfg.unfinished_pause_s:
                self._close(now)
            return
        guess: _Guess = now.guess.result()
        if quiet_s >= self._pause_after(guess):
            self._close(now)
            return
        if now.shown is not now.guess and guess.text:
            self._on_partial(guess.text, guess.language)
        now.shown = now.guess
        if guess.state == UNFINISHED and quiet_s >= self.cfg.complete_pause_s and not now.encouraged:
            now.encouraged = True
            self._cue({"suggested_cue": "head_tilt_listening"})

    def _pause_after(self, guess: _Guess) -> float:
        if guess.state == URGENT:
            return 0.0
        return self.cfg.unfinished_pause_s if guess.state == UNFINISHED else self.cfg.complete_pause_s

    def _ask(self, utterance: _Utterance) -> "Future[_Guess]":
        reader = utterance.read_along(self._open_reader, self.cfg.samplerate)
        return self._pool.submit(self._guess, bytes(utterance.pcm), reader.text() if reader else None)

    def _guess(self, pcm: bytes, heard: Optional[Future]) -> _Guess:
        try:
            text, language = self._transcribe(pcm, heard)
        except Exception as exc:
            logger.warning("recognize_pcm error: %s", exc)
            return _Guess(pcm)
        return _Guess(pcm, text, language, sentence_state(text, language))

    # -- sentences out ----------------------------------------------------
    def _begin(self, preroll: bytes) -> None:
        self._now.forget_guess()
        self._next(preroll)

    def _next(self, preroll: bytes = b"") -> None:
        self._now = _Utterance(preroll)
        self._caller.begin()
        self.turns.start_listening(current_time_s=self.clock)

    def _close(self, now: _Utterance) -> None:
        now.guess = now.guess or self._ask(now)
        self._closed.append(now)
        self._next()

    def _give_up(self, now: _Utterance) -> None:
        if now.noticed:
            self._cue({"suggested_cue": "speech_dropped"})
        self._begin(bytes(now.pcm[-self._preroll:]))

    def sentences(self, *, wait: bool = False) -> Iterator[Sentence]:
        """Finished sentences whose text is known, oldest first; `wait` also takes the ones still being read."""
        while self._closed and (wait or self._closed[0].guess.done()):
            done = self._closed.popleft()
            guess: _Guess = done.guess.result()
            guess = guess if guess.text else done.words.understood()  # what was understood is not lost in later noise
            if guess.text:
                logger.info("Speech recognised: %r (lang=%s)", guess.text, guess.language)
                yield Sentence(guess.text, guess.language, time.time() - (self.clock - done.last_voice_at), guess.pcm)
            elif done.noticed:
                self._cue({"suggested_cue": "speech_dropped"})

    def finish(self) -> Iterator[Sentence]:
        """The microphone was closed: what was said last still counts."""
        now = self._now
        if now.voiced_s > self.turns.min_speech_duration_s and len(now.pcm) >= self.cfg.min_utterance_s * self._bytes_per_s:
            self._close(now)
        yield from self.sentences(wait=True)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
