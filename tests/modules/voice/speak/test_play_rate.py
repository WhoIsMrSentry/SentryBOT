"""EMA speaks at 48 kHz; the robot threw half of it away without a filter, which folds every "s" back as a hiss."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import yaml

from modules.voice.played_sound import resample
from modules.voice.speak.services import player as player_mod
from modules.voice.speak.services.pcm import PCM


class _Card:
    """A sound card that takes only `takes` Hz."""

    def __init__(self, *takes: int) -> None:
        self.takes, self.played = takes, []

    def check_output_settings(self, device, samplerate, channels):
        if samplerate not in self.takes:
            raise ValueError("Invalid sample rate")

    def query_devices(self, device, kind):
        return {"default_samplerate": float(self.takes[0])}

    def play(self, data, samplerate, device, blocking):
        self.played.append((data, samplerate))

    def stop(self):
        pass


def _tone(hz: float, rate: int) -> np.ndarray:
    return np.sin(2 * np.pi * hz * np.arange(rate // 10) / rate).astype(np.float32)


@pytest.mark.parametrize(
    "setting, takes, voice, played_at",
    [(0, (48000, 22050), 48000, 48000), (0, (48000, 22050), 22050, 22050), (0, (44100,), 48000, 44100), (16000, (48000,), 48000, 16000)],
)
def test_a_voice_is_played_as_it_was_made_where_the_card_can(monkeypatch, setting, takes, voice, played_at):
    card = _Card(*takes)
    monkeypatch.setattr(player_mod, "sd", card)
    player = player_mod.AudioPlayer({"samplerate": setting})
    monkeypatch.setattr(player_mod, "_quiet_until", 0.0)
    player.play_blocking(PCM(data=_tone(440, voice), samplerate=voice, channels=1))
    data, rate = card.played[0]
    assert rate == played_at and data.shape == (played_at // 10,)


def test_what_a_lower_rate_cannot_carry_does_not_come_back_as_noise():
    assert np.abs(resample(_tone(15000, 48000), 48000, 22050)).max() < 0.05
    assert np.sqrt(np.mean(resample(_tone(3000, 48000), 48000, 22050) ** 2)) == pytest.approx(0.707, abs=0.01)


@pytest.mark.parametrize("path", ["config/agent.yaml", "modules/voice/speak/config/config.yml"])
def test_the_settings_keep_the_voice_as_it_is(path):
    settings = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    assert (settings.get("speak") or settings)["audio_out"]["samplerate"] == 0
