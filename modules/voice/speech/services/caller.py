"""Whose voice is it, when somebody else keeps talking in the room?

A television never falls silent, so silence cannot tell when the sentence after the wake word is over. But who
calls the robot is mostly nearer to it, and louder, than the television. The room is measured before the wake
word; from then on what is not clearly louder than the room counts as silence, once the caller was heard.
"""
from __future__ import annotations

import logging
import math
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Iterable, List, Optional, Tuple

logger = logging.getLogger("speech.caller")

_SPAN_S = 0.5  # a syllable is loud and the gap after it is not: loudness is judged over this long ...
_LOUD_PART = 0.3  # ... by what this part of it reaches
_ROOM_PART = 0.25  # the room is as loud as this part of its voices
_WAKEWORD_S = 1.0
_LEAST_ROOM_S = 1.0


@dataclass
class CallerConfig:
    louder: float = 1.5  # this many times as loud as the room: the caller
    like_wakeword: float = 0.4  # nobody says a sentence much more quietly than the wake word
    room_memory_s: float = 10.0
    busy_room: float = 0.5  # voices during this part of the time: somebody else keeps talking
    longest_s: float = 8.0  # a sentence in a busy room whose speaker cannot be told from the room

    @classmethod
    def read(cls, cfg: Any) -> "CallerConfig":
        given = cfg if isinstance(cfg, dict) else {}
        return cls(**{name: float(given.get(name, getattr(cls, name))) for name in cls.__dataclass_fields__})


@dataclass
class _Heard:
    at: float  # on the clock of the sound, at its end
    seconds: float
    level: float
    voice: bool


def _reached(levels: Iterable[float], part: float) -> float:
    """The loudness that this part of the levels reaches."""
    ordered = sorted(levels, reverse=True)
    return ordered[int(len(ordered) * part)] if ordered else 0.0


class _Loudness:
    """How loud the last half second was, without its gaps and single clicks."""

    def __init__(self) -> None:
        self._frames: Deque[Tuple[float, float]] = deque()
        self._total_s = 0.0

    def add(self, loudness: float, seconds: float) -> float:
        self._frames.append((loudness, seconds))
        self._total_s += seconds
        while self._total_s - self._frames[0][1] >= _SPAN_S:
            self._total_s -= self._frames.popleft()[1]
        return _reached((loudness for loudness, _ in self._frames), _LOUD_PART)


class Caller:
    def __init__(self, cfg: Optional[CallerConfig] = None) -> None:
        self.cfg = cfg or CallerConfig()
        self.called = False
        self._loudness = _Loudness()
        self._clock = 0.0
        self._heard: Deque[_Heard] = deque()  # what the room said, without the robot's own voice
        self._heard_s = 0.0
        self._room = 0.0  # loudness of the voices in the room; 0: nobody else keeps talking
        self._wakeword = 0.0
        self._limit = 0.0  # the caller is louder than this; 0: not heard yet
        self._sentence: List[_Heard] = []

    # -- the room ----------------------------------------------------------
    def call(self, ago_s: float) -> None:
        """The wake word was heard; it ended `ago_s` seconds of sound before now."""
        ended_at = self._clock - ago_s
        began_at = ended_at - _WAKEWORD_S
        self.called = True
        self._room = self._level_of([heard for heard in self._heard if heard.at <= began_at])
        self._wakeword = max((heard.level for heard in self._heard if began_at < heard.at <= ended_at), default=0.0)
        self._loudness = _Loudness()  # the wake word is not the beginning of the sentence
        self.begin()
        if self._room:
            logger.info("Somebody else keeps talking: loudness %.0f, the wake word had %.0f", self._room, self._wakeword)

    def _level_of(self, room: List[_Heard]) -> float:
        voices = [heard for heard in room if heard.voice]
        voices_s = sum(heard.seconds for heard in voices)
        busy = voices_s >= max(_LEAST_ROOM_S, self.cfg.busy_room * sum(heard.seconds for heard in room))
        return _reached((heard.level for heard in voices), _ROOM_PART) if busy else 0.0

    def _remember(self, heard: _Heard) -> None:
        self._heard.append(heard)
        self._heard_s += heard.seconds
        while self._heard_s > self.cfg.room_memory_s:
            self._heard_s -= self._heard.popleft().seconds

    def leave(self) -> None:
        """The sentence is here, or none came."""
        self.called = False
        self._room = 0.0
        self.begin()

    # -- the sentence --------------------------------------------------------
    def begin(self) -> None:
        """A new sentence begins; the caller was not heard in it yet."""
        self._limit = 0.0
        self._sentence.clear()

    def is_talking(self, loudness: float, seconds: float, voice: bool, own_voice: bool = False) -> bool:
        """Is the voice in this frame the one of the caller? `own_voice`: it is the robot that is heard."""
        self._clock += seconds
        heard = _Heard(self._clock, seconds, self._loudness.add(loudness, seconds), voice)
        if own_voice:
            return voice
        if not self.called:
            self._remember(heard)
        elif self._room:
            self._sentence.append(heard)
            if heard.level >= max(self._room * self.cfg.louder, self._wakeword * self.cfg.like_wakeword):
                self._limit = self._room * math.sqrt(self.cfg.louder)
            return voice and heard.level >= self._limit
        return voice

    @property
    def is_known(self) -> bool:
        """The caller is told from the room."""
        return self._limit > 0.0

    @property
    def talks_for_s(self) -> float:
        """How long ago the caller began; what was heard before that came from the room."""
        began = next((heard for heard in self._sentence if heard.level >= self._limit), None)
        return self._clock - began.at + began.seconds if began else 0.0

    @property
    def longest_s(self) -> Optional[float]:
        """The longest a sentence may be if its end cannot be heard."""
        return self.cfg.longest_s if self._room and not self.is_known else None

    @property
    def is_silent(self) -> bool:
        """The wake word stood out from the room and nothing since then has: only the television talked."""
        return bool(self._room) and not self.is_known and self._wakeword >= self._room * self.cfg.louder


__all__ = ["Caller", "CallerConfig"]
