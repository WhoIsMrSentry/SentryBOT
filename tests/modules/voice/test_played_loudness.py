"""How loud the robot's own voice is right now: what its mouth and its lights follow."""

from __future__ import annotations

import numpy as np
import pytest

from modules.voice.played_sound import PlayedSound

RATE = 22050


def _speech(seconds=2.0, gain=0.3):
    """Loud, silent, loud: half a second each."""
    t = np.arange(int(seconds * RATE)) / RATE
    return (gain * np.sin(2 * np.pi * 180 * t) * ((t * 2).astype(int) % 2 == 0)).astype(np.float32)


def test_loudness_follows_the_words_and_the_pauses():
    played = PlayedSound()
    played.started(_speech(), RATE, at=100.0)
    assert played.loudness(100.25) > 0.8
    assert played.loudness(100.75) < 0.05
    assert played.loudness(101.25) > 0.8


def test_a_quiet_voice_moves_the_mouth_as_much_as_a_loud_one():
    loud, quiet = PlayedSound(), PlayedSound()
    loud.started(_speech(gain=0.9), RATE, at=0.0)
    quiet.started(_speech(gain=0.05), RATE, at=0.0)
    assert quiet.loudness(0.25) == pytest.approx(loud.loudness(0.25), abs=0.05)


def test_no_voice_is_not_the_same_as_a_pause():
    played = PlayedSound()
    assert played.loudness(5.0) is None
    played.started(_speech(), RATE, at=10.0)
    assert played.loudness(9.9) is None
    assert played.loudness(12.1) == 0.0  # the next sentence may follow at once
    assert played.loudness(12.6) is None


def test_the_sound_card_is_late_and_so_is_the_mouth():
    played = PlayedSound()
    played.started(_speech(), RATE, at=0.0, delay_s=0.2)
    assert played.loudness(0.1) is None
    assert played.loudness(0.6) > 0.8 and played.loudness(0.9) < 0.05


def test_interrupted_means_the_mouth_closes():
    played = PlayedSound()
    played.started(_speech(4.0), RATE, at=0.0)
    played.stopped(1.1)
    assert played.loudness(1.3) == 0.0
    assert played.loudness(2.1) is None


def test_silence_only_is_no_reason_to_open_the_mouth():
    played = PlayedSound()
    played.started(np.zeros(RATE, dtype=np.float32), RATE, at=0.0)
    assert played.loudness(0.5) == 0.0


def test_the_player_reports_how_late_the_sound_card_is(monkeypatch):
    from types import SimpleNamespace

    from modules.voice.played_sound import played_sound
    from modules.voice.speak.services import player
    from modules.voice.speak.services.pcm import PCM

    seen = []
    fake = SimpleNamespace(play=lambda *a, **k: None, stop=lambda: None, get_stream=lambda: SimpleNamespace(latency=0.12))
    monkeypatch.setattr(player, "sd", fake)
    monkeypatch.setattr(played_sound(), "started", lambda *a, **k: seen.append((a, k)))
    player.AudioPlayer({"samplerate": RATE}).play_blocking(PCM(data=np.zeros(200, dtype=np.float32), samplerate=RATE, channels=1))
    assert seen[0][1] == {"delay_s": 0.12}
