"""A voice is told from the noise of the room, with the neural detector and without it."""
from __future__ import annotations

import numpy as np
import pytest

from modules.voice.speech.services import voice_activity
from modules.voice.speech.services.voice_activity import NoiseFloor, VoiceActivity, silero_model_path

_rng = np.random.default_rng(3)


def _feed(ear: VoiceActivity, level: float, frames: int) -> list[bool]:
    heard = []
    for _ in range(frames):
        samples = _rng.normal(0.0, level * 1.2533, 480).astype(np.int16)
        heard.append(ear.hears_voice(samples, float(np.mean(np.abs(samples)))))
    return heard


def test_loudness_learns_the_noise_of_the_room():
    ear = VoiceActivity({"engine": "energy"}, threshold=130.0)
    assert ear.engine == "energy"
    assert all(_feed(ear, 160, 10))  # not learned yet
    _feed(ear, 160, 80)
    assert not any(_feed(ear, 160, 30))
    assert all(_feed(ear, 1200, 30))


def test_noise_floor_forgets_a_noise_that_stopped_and_stays_below_a_loud_voice():
    floor = NoiseFloor(highest=600)
    assert [floor.update(5000, 0.03) for _ in range(100)][-1] == 600
    assert [floor.update(20, 0.03) for _ in range(100)][-1] == 20


def test_missing_model_falls_back_to_loudness(monkeypatch):
    monkeypatch.setattr(voice_activity, "silero_model_path", lambda _configured="": None)
    ear = VoiceActivity({"engine": "auto"})
    assert ear.engine == "energy"
    assert ear.shortest_speech_s(0.15) == 0.15
    assert silero_model_path("no/such/file.onnx") is None


@pytest.mark.skipif(silero_model_path() is None, reason="Silero model file is not installed")
def test_neural_detector_ignores_noise_and_clicks_of_any_loudness():
    ear = VoiceActivity({"engine": "auto"}, threshold=130.0)
    assert ear.engine == "silero"
    assert not any(_feed(ear, 160, 60))
    assert not any(_feed(ear, 4000, 2) + _feed(ear, 160, 30))
