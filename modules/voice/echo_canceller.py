"""Takes the robot's own voice out of the microphone sound, so that a normal voice is enough to interrupt it.

A linear filter learns how the loudspeaker sounds at the microphone and subtracts it. Unlike a ready-made
canceller it does not muffle a person who talks at the same time. It needs the played sound at the exact
moment; the sound card starts every sentence a little earlier or later, so the delay is found anew from the
first 0.3 s of each sentence. Until then what is heard counts as the robot itself. When the filter is no
good, both answers are false and the caller falls back to loudness.

Microphone and loudspeaker must run on one clock, as they do on the head board (both on the same I2S bus);
with two sound cards the filter stays unreliable and changes nothing.
"""
from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from typing import Deque, Optional

import numpy as np

from modules.voice.played_sound import RATE, Clip, PlayedSound, played_sound

logger = logging.getLogger("voice.echo")

_BLOCK = 240  # 15 ms
_PARTS = 9  # the filter covers 135 ms of room
_LEAD = 128  # samples the direct sound is placed after the start of the filter
_EARLIEST, _LATEST = int(-0.05 * RATE), int(0.6 * RATE)  # how late the sound may reach the microphone
_ALIGN_S = 0.3  # of voice needed to find the delay
_GIVE_UP_S = 1.5
_LEARN_S = 2.0  # the first sentence teaches the filter; if that takes longer it does not work here
_HOLD = 3  # chunks a voice may dip without being cut
_LOST_S = 0.08  # sound missing from the microphone stream: align again
_CLEAR_PEAK = 1.4  # the right delay stands out by this much; before the echo arrives many look alike
_GOOD_RATIO = 10.0  # the filter is trusted once it takes out 10 dB
_AUDIBLE = 300.0  # loudness from which a played sample counts as voice
_FAINT = 60.0  # below this the microphone hears nothing the filter could be judged by
_PERSON = 3.0  # this much louder than what the filter usually leaves over: somebody else talks


@dataclass
class Cleaned:
    sound: np.ndarray  # int16, without the robot's voice
    reliable: bool  # the filter works: `sound` can be used as it is
    own_voice_only: bool  # nobody else talks, or it is too early in the sentence to tell


class _Filter:
    """Frequency domain Kalman filter in partitions."""

    def __init__(self) -> None:
        self.weights = np.zeros((_PARTS, _BLOCK + 1), dtype=complex)
        self._doubt = np.ones((_PARTS, _BLOCK + 1))
        self._rest = np.full(_BLOCK + 1, 1e4)
        self.start_clip()

    def start_clip(self) -> None:
        self._played = np.zeros((_PARTS, _BLOCK + 1), dtype=complex)
        self._last = np.zeros(2 * _BLOCK)

    def step(self, mic: np.ndarray, played: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Returns (what is left, the echo that was taken out)."""
        self._last = np.concatenate([self._last[_BLOCK:], played])
        self._played = np.roll(self._played, 1, axis=0)
        self._played[0] = np.fft.rfft(self._last)
        echo = np.fft.irfft((self.weights * self._played).sum(axis=0))[_BLOCK:]
        left = mic - echo
        self._learn(np.fft.rfft(np.concatenate([np.zeros(_BLOCK), left])))
        return left, echo

    def _learn(self, left: np.ndarray) -> None:
        self._rest = 0.9 * self._rest + 0.1 * np.abs(left) ** 2
        power = np.abs(self._played) ** 2
        gain = self._doubt * np.conj(self._played) / ((self._doubt * power).sum(axis=0) + self._rest + 100.0)
        change = np.fft.irfft(gain * left, axis=1)
        change[:, _BLOCK:] = 0.0
        self.weights += np.fft.rfft(change, axis=1)
        shrink = np.maximum(1.0 - 0.5 * np.real(gain * self._played), 0.0)
        self._doubt = self._doubt * shrink + 1e-3 * np.abs(self.weights) ** 2 + 1e-7


def _delay(mic: np.ndarray, played: np.ndarray) -> Optional[int]:
    """How many samples `mic` is behind `played[_LATEST:]`, if that can be told."""
    size = 1 << int(np.ceil(np.log2(len(mic) + len(played))))
    cross = np.fft.rfft(mic, size) * np.conj(np.fft.rfft(played, size))
    match = np.fft.irfft(cross / (np.abs(cross) ** 0.8 + 1e-9), size)
    lags = np.arange(_EARLIEST, _LATEST)
    found = np.abs(match[(lags - _LATEST) % size])
    best = int(np.argmax(found))
    peak = found[best]
    found[max(0, best - 5) : best + 6] = 0.0
    return int(lags[best]) if peak > _CLEAR_PEAK * found.max() else None


class EchoCanceller:
    def __init__(self, played: Optional[PlayedSound] = None) -> None:
        self._sound = played or played_sound()
        self._filter = _Filter()
        self._good = False
        self._leak = 1.0  # what the filter usually leaves over, as a share of the echo it takes out
        self._clip: Optional[Clip] = None

    def clean(self, mic: np.ndarray, heard_at: float) -> Cleaned:
        """`mic` is int16 mono at 16 kHz, `heard_at` the wall time of its last sample."""
        clip = self._sound.heard_at(heard_at)
        if clip is None:
            self._clip = None
            return Cleaned(mic, False, False)
        first = int((heard_at - clip.started_at) * RATE) - len(mic)
        if clip is not self._clip or self._slipped(first):
            self._begin(clip, first)
        self._taken += len(mic)
        self._waiting = np.concatenate([self._waiting, mic.astype(np.float64)])
        if self._aligned:
            return self._filtered()
        if not self._align():
            return Cleaned(mic, False, not self._hopeless)
        first_time = self._filtered()  # with all the sound since the sentence began, which was handed out before
        return Cleaned(first_time.sound[-len(mic) :], first_time.reliable, first_time.own_voice_only)

    def _begin(self, clip: Clip, first: int) -> None:
        self._clip = clip
        self._origin = self._at = first  # number of the clip's sample that belongs to the first waiting one
        self._taken = 0
        self._late: Deque[int] = deque(maxlen=6)
        self._least_late = 0
        self._waiting = np.zeros(0)  # microphone sound not filtered yet
        self._aligned = self._hopeless = False
        self._mic_power = self._left_power = 0.0
        self._person = 0  # chunks for which a voice heard just now still counts
        self._echoes: Deque[float] = deque(maxlen=3)
        self._filter.start_clip()

    def _slipped(self, first: int) -> bool:
        """Time stamps may come late now and then; when they stay late, sound was lost on the way."""
        late = first - self._origin - self._taken
        self._late.append(late)
        self._least_late = min(self._least_late, late)
        return len(self._late) == self._late.maxlen and min(self._late) - self._least_late > _LOST_S * RATE

    def _align(self) -> bool:
        if self._hopeless:
            return False
        count = len(self._waiting)
        played = self._clip.between(self._at - _LATEST, _LATEST + count - _EARLIEST)
        lag = _delay(self._waiting, played) if self._voice_in(played[_LATEST:]) else None
        self._aligned = lag is not None
        if lag is not None:
            self._at += _LEAD - lag
        else:
            self._hopeless = count > _GIVE_UP_S * RATE
        return self._aligned

    @staticmethod
    def _voice_in(played: np.ndarray) -> bool:
        return np.count_nonzero(np.abs(played) > _AUDIBLE) >= 0.5 * _ALIGN_S * RATE

    def _filtered(self) -> Cleaned:
        """Whole blocks only; the rest is kept for the next call, so nothing is lost."""
        blocks = len(self._waiting) // _BLOCK
        sound, echoes = [np.zeros(0)], [0.0]
        for number in range(blocks):
            mic = self._waiting[number * _BLOCK : (number + 1) * _BLOCK]
            left, echo = self._filter.step(mic, self._clip.between(self._at + number * _BLOCK, _BLOCK))
            self._judge(mic, left)
            sound.append(left)
            echoes.append(_loudness(echo))
        self._waiting = self._waiting[blocks * _BLOCK :]
        self._at += blocks * _BLOCK
        out = np.concatenate(sound)
        self._person = _HOLD if self._somebody_else(out, max(echoes)) else max(0, self._person - 1)
        own_only = self._person == 0 if self._good else self._taken < _LEARN_S * RATE
        return Cleaned(np.clip(out, -32768, 32767).astype(np.int16), self._good, own_only)

    def _judge(self, mic: np.ndarray, left: np.ndarray) -> None:
        if _loudness(mic) < _FAINT:
            return
        self._mic_power += 0.05 * (float(np.mean(mic**2)) - self._mic_power)
        self._left_power += 0.05 * (float(np.mean(left**2)) - self._left_power)
        if self._mic_power > _GOOD_RATIO * self._left_power:
            self._good = True
        elif self._left_power > 2.0 * self._mic_power:  # it adds noise: the room changed too much
            logger.info("Echo filter starts over")
            self._filter = _Filter()
            self._good, self._left_power = False, self._mic_power

    def _somebody_else(self, left: np.ndarray, echo: float) -> bool:
        self._echoes.append(echo)
        loudest = max(self._echoes)
        if loudest < _FAINT or not left.size:
            return True  # the robot is silent just now
        share = _loudness(left) / loudest
        self._leak += (0.3 if share < self._leak else 0.01) * (share - self._leak)
        return share > _PERSON * self._leak


def _loudness(sound: np.ndarray) -> float:
    return float(np.sqrt(np.mean(sound**2)))
