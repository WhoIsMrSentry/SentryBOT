"""What the loudspeaker was given, on the wall clock.

The microphone path takes it out again; the mouth and the lights follow its loudness.
"""
from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass
from typing import Deque, Optional

import numpy as np

RATE = 16000
_TAIL_S = 0.7  # the room and the sound card still sound this long after the last sample was handed over
_WINDOW = RATE // 50  # one loudness value for 20 ms
_NEXT_SENTENCE_S = 0.5  # this long after a sentence the robot still counts as speaking


def resample(samples: np.ndarray, rate: int, to_rate: int = RATE) -> np.ndarray:
    """One channel at another rate; what the new rate cannot carry is left out instead of coming back as noise."""
    count = int(round(len(samples) * to_rate / rate))
    if rate == to_rate or count < 2:
        return samples
    spectrum = np.fft.rfft(samples)
    keep = np.zeros(count // 2 + 1, dtype=spectrum.dtype)
    shared = min(len(keep), len(spectrum))
    keep[:shared] = spectrum[:shared]
    return np.fft.irfft(keep, count) * (count / len(samples))


def _loudness(samples: np.ndarray) -> np.ndarray:
    """0 to 1 for every 20 ms, measured against the loud parts of the same sentence."""
    windows = len(samples) // _WINDOW
    if windows == 0:
        return np.zeros(1)
    rms = np.sqrt(np.mean(np.square(samples[: windows * _WINDOW].reshape(windows, _WINDOW)), axis=1))
    loud = float(np.percentile(rms, 90))
    return np.clip(rms / loud, 0.0, 1.0) ** 0.7 if loud > 1.0 else np.zeros(windows)


@dataclass
class Clip:
    """One spoken sentence at 16 kHz in int16 loudness; `started_at` is when the sound card got it."""

    samples: np.ndarray
    started_at: float
    ended_at: float
    delay_s: float = 0.0  # until the loudspeaker is heard
    loudness: Optional[np.ndarray] = None

    def between(self, first: int, count: int) -> np.ndarray:
        """`count` samples from number `first` on; silence where the clip has none."""
        out = np.zeros(count)
        begin, end = max(0, first), min(len(self.samples), first + count)
        if end > begin:
            out[begin - first : end - first] = self.samples[begin:end]
        return out


class PlayedSound:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clips: Deque[Clip] = deque(maxlen=4)

    def started(self, samples: np.ndarray, samplerate: int, at: float, delay_s: float = 0.0) -> None:
        """`samples` are floats between -1 and 1, one or more channels."""
        mono = samples.mean(axis=1) if samples.ndim == 2 else samples
        clip = Clip(resample(np.asarray(mono, dtype=np.float64), samplerate) * 32767.0, at, at + len(mono) / samplerate, delay_s)
        clip.loudness = _loudness(clip.samples)
        with self._lock:
            self._clips.append(clip)

    def stopped(self, at: float) -> None:
        with self._lock:
            if self._clips and at < self._clips[-1].ended_at:
                clip = self._clips[-1]
                clip.samples = clip.samples[: max(0, int((at - clip.started_at) * RATE))]
                clip.ended_at = at

    def heard_at(self, at: float) -> Optional[Clip]:
        """The clip that can be in the air at this moment."""
        with self._lock:
            for clip in reversed(self._clips):
                if clip.started_at <= at < clip.ended_at + _TAIL_S:
                    return clip
        return None


    def loudness(self, at: float) -> Optional[float]:
        """How loud the robot speaks at this moment, 0 to 1; None when it does not speak."""
        with self._lock:
            for clip in reversed(self._clips):
                heard, end = at - clip.delay_s, clip.ended_at
                if not clip.started_at <= heard < end + _NEXT_SENTENCE_S:
                    continue
                window = int((heard - clip.started_at) * RATE) // _WINDOW
                speaks = heard < end and clip.loudness is not None and window < len(clip.loudness)
                return float(clip.loudness[window]) if speaks else 0.0
        return None


_PLAYED = PlayedSound()


def played_sound() -> PlayedSound:
    """The one loudspeaker of this process."""
    return _PLAYED
