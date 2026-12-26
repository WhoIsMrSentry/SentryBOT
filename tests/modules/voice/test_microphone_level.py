"""How loud the microphone hears the room, for the picture on the web console."""
from __future__ import annotations

import time

import numpy as np
import pytest

from modules.voice.audio_router import AudioCapture, AudioConfig, SharedVAD


def _frame(amplitude):
    return np.full(480, int(amplitude * 32768), np.int16)


@pytest.mark.parametrize(("amplitude", "level"), [(0.0, 0.0), (0.001, 0.0), (0.0133, 0.5), (0.178, 1.0), (0.9, 1.0)])
def test_silence_is_0_and_somebody_close_by_is_1(amplitude, level):
    vad = SharedVAD()
    vad.process(_frame(amplitude))
    assert vad.level == pytest.approx(level, abs=0.03)


def test_it_falls_slowly_so_that_a_meter_can_follow():
    vad = SharedVAD()
    levels = [(vad.process(_frame(a)), vad.level)[1] for a in (0.1, 0, 0, 0)]
    assert levels == sorted(levels, reverse=True) and levels[-1] > 0.5


def test_a_microphone_without_sound_has_no_level():
    capture = AudioCapture(AudioConfig())
    assert capture.level is None
    capture._running, capture._last_frame_time = True, time.time()
    assert capture.level == 0.0
    capture._last_frame_time -= 2
    assert capture.level is None
