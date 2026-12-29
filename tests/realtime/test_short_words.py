"""One-word commands must survive the noise filter."""
from __future__ import annotations

import math
import struct

import pytest

from modules.voice.speech.config_loader import load_config
from modules.voice.speech.services.recognizer import Recognizer

RATE = 16000
CHUNK = 1024


def _pcm(seconds: float, amplitude: int) -> bytes:
    n = int(seconds * RATE)
    return b"".join(struct.pack("<h", int(amplitude * math.sin(i * 0.17))) for i in range(n))


def _heard(word_s: float) -> int:
    """Number of utterances the shipped settings hand to speech-to-text."""
    cfg = load_config()["recognition"]
    # A tone is no voice, so the neural detector rightly ignores it; the loudness detector is what runs without its file.
    rec = Recognizer({**cfg, "vad": {**cfg["vad"], "engine": "energy"}})
    rec.recognize_pcm = lambda pcm: ("dur", "tr")
    rec._ensure_model = lambda: None
    audio = _pcm(0.5, 0) + _pcm(word_s, 6000) + _pcm(1.5, 0)
    return len(list(rec.run(audio[i:i + CHUNK * 2] for i in range(0, len(audio), CHUNK * 2))))


@pytest.mark.parametrize("word_s", [0.28, 0.35, 0.6])
def test_short_word_is_transcribed(word_s):
    assert _heard(word_s) == 1


def test_click_is_ignored():
    assert _heard(0.05) == 0
