"""Who uses the echo canceller, and what happens to the sound it returns."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from modules.voice import played_sound as played_module
from modules.voice.audio_router import AudioCapture, AudioConfig, SoundChunk
from modules.voice.echo_canceller import Cleaned
from modules.voice.speak.services import player as player_module
from modules.voice.speak.services.pcm import PCM
from modules.voice.speech.services.audio_filters import SoftwareEchoGate, SpeechAudioFilterMixin
from modules.voice.wakeword.xWakewordService import WakewordService

LOUD = np.full(1024, 4000, dtype=np.int16)
VOICE = np.full(1024, 900, dtype=np.int16)


def _canceller(*answer: Any) -> Any:
    return SimpleNamespace(clean=lambda _mic, _heard_at: Cleaned(*answer))


def _ears(canceller: Any) -> Any:
    class Ears(SpeechAudioFilterMixin):
        _stt_input_gain, _auto_language = 1.0, False

    ears = Ears()
    ears._echo_canceller, ears._echo_gate = canceller, SoftwareEchoGate(suppression_gain=0.0, barge_in_ratio=2.0)
    ears._echo_gate.set_tts_playback(True, 1000.0)
    return ears


@pytest.mark.parametrize(
    "answer, loudest, counts_as_echo",
    [
        ((VOICE, True, False), 900, False),  # a person at normal loudness is heard over the robot
        ((VOICE, True, True), 90, True),  # what is left of the robot itself is not
        ((LOUD, False, True), 400, True),  # the delay is not known yet: loud, but the robot itself
        ((LOUD, False, False), 4000, False),  # the filter does not work here: loudness decides as before
    ],
)
def test_the_ears_believe_the_filter_when_it_works(answer, loudest, counts_as_echo):
    ears = _ears(_canceller(*answer))
    out = np.frombuffer(ears._condition_mono_chunk(LOUD.tobytes(), 4000.0, heard_at=5.0), dtype=np.int16)
    assert int(np.abs(out).max()) == loudest
    assert ears._last_frame_echo_suppressed is counts_as_echo


def test_the_wake_word_is_listened_for_while_the_robot_talks():
    service = object.__new__(WakewordService)
    service._channels, service._echo_canceller = 2, _canceller(VOICE, True, False)
    service._vad_gate_enabled, service._vad_min_rms, service._energy_gate_passed = False, 0.0, 0
    service._energy_gate_skipped, service._stop_event = 0, SimpleNamespace(is_set=lambda: False)
    chunk = SoundChunk.at(np.repeat(LOUD, 2).tobytes(), 5.0)
    assert list(service._gated_stream([chunk])) == [np.repeat(VOICE, 2).tobytes()]
    service._echo_canceller = None  # the model finds the wake word over the robot's voice as well, if it is not too loud
    assert list(service._gated_stream([chunk])) == [chunk]


def test_the_microphone_stream_tells_when_the_sound_was_heard():
    capture = AudioCapture(AudioConfig(channels=1))
    capture._running = True
    stream = capture.stream()
    real_register = capture.register_consumer

    def register(name: str, consumer: Any, callback: Any = None) -> None:
        real_register(name, consumer, callback)
        consumer.on_audio_frame(VOICE, 123.5)

    capture.register_consumer = register  # type: ignore[method-assign]
    chunk = next(stream)
    stream.close()
    assert chunk == VOICE.tobytes() and chunk.heard_at == 123.5


def test_the_player_tells_what_it_plays_and_when_it_is_cut(monkeypatch):
    heard = played_module.PlayedSound()
    monkeypatch.setattr(played_module, "_PLAYED", heard)
    speaker = player_module.AudioPlayer({"samplerate": 16000})
    monkeypatch.setattr(
        player_module, "sd", SimpleNamespace(play=lambda *_a, **_k: speaker._play_stop.set(), stop=lambda: None)
    )
    speaker.play_blocking(PCM(data=np.ones(32000, dtype=np.float32), samplerate=16000, channels=1))
    clip = heard._clips[-1]
    assert clip.ended_at - clip.started_at < 0.5 and len(clip.samples) < 8000
