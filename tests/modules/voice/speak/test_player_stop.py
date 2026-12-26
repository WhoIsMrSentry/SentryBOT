"""Cutting the sound: "Hey Mycroft" must silence the robot at once."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import numpy as np

from modules.voice.speak.services import player as player_module
from modules.voice.speak.services.pcm import PCM


class _SoundCard:
    """Remembers which thread did what to the stream."""

    def __init__(self) -> None:
        self.done: list[tuple[str, int]] = []
        self.playing = threading.Event()

    def _note(self, what: str) -> None:
        self.done.append((what, threading.get_ident()))

    def play(self, *_args, **_kw) -> None:
        self._note("play")
        self.playing.set()

    def stop(self) -> None:
        self._note("stop")

    def get_stream(self) -> SimpleNamespace:
        return SimpleNamespace(latency=0.0, abort=lambda: self._note("abort"))


def test_only_the_thread_that_plays_touches_the_sound_card(monkeypatch) -> None:
    """Two threads that stop one PortAudio stream wait for each other: the robot went on for seven seconds."""
    card = _SoundCard()
    monkeypatch.setattr(player_module, "sd", card)
    player = player_module.AudioPlayer({"samplerate": 22050})
    sound = PCM(data=np.zeros(22050 * 5, np.float32), samplerate=22050, channels=1)
    talk = threading.Thread(target=player.play_blocking, args=(sound,))
    talk.start()
    assert card.playing.wait(2.0)

    asked = time.monotonic()
    player.stop_playback()
    talk.join(2.0)

    assert not talk.is_alive() and time.monotonic() - asked < 1.0
    assert [what for what, _thread in card.done] == ["play", "abort", "stop"]
    assert {thread for _what, thread in card.done} == {talk.ident}
