"""The robot's own voice is taken out of the microphone; a person who talks at the same time stays."""
from __future__ import annotations

from typing import Any, List, Optional

import numpy as np
import pytest

from modules.voice.echo_canceller import Cleaned, EchoCanceller
from modules.voice.played_sound import RATE, PlayedSound

CHUNK, T0 = 1024, 1000.0


def _voice(seed: int, seconds: float) -> np.ndarray:
    """Noise with the rhythm and the dull sound of speech, int16 loudness."""
    rng = np.random.default_rng(seed)
    count = int(seconds * RATE)
    sound = np.convolve(rng.normal(0, 1, count), np.exp(-np.arange(40) / 8.0), mode="same")
    rhythm = np.clip(np.interp(np.arange(count), np.arange(0, count, 1600), rng.uniform(-0.3, 1.0, -(-count // 1600))), 0.0, 1.0)
    return sound * rhythm / np.std(sound * rhythm) * 2500.0


def _room(sound: np.ndarray, delay_s: float) -> np.ndarray:
    rng = np.random.default_rng(1)
    answer = np.zeros(1600)
    answer[0] = 0.6
    answer[100:] = rng.normal(0, 0.02, 1500) * np.exp(-np.arange(1500) / 400.0)
    return np.concatenate([np.zeros(int(delay_s * RATE)), np.convolve(sound, answer)])


class _Scene:
    """Three sentences with a different delay each, heard through a microphone."""

    def __init__(self, delays: tuple[float, ...] = (0.12, 0.09, 0.15)) -> None:
        self.played = PlayedSound()
        self.sentences = [_voice(number, 3.0) for number in range(len(delays))]
        self.starts = [0.5 + number * 3.4 for number in range(len(delays))]
        self.mic = np.random.default_rng(9).normal(0, 20, int((self.starts[-1] + 4.0) * RATE))
        for start, sentence, delay in zip(self.starts, self.sentences, delays):
            self.add(start, _room(sentence, delay))

    def add(self, at_s: float, sound: np.ndarray) -> None:
        first = int(at_s * RATE)
        self.mic[first : first + len(sound)] += sound[: len(self.mic) - first]

    def hear(self, lose: Optional[int] = None) -> List[Cleaned]:
        canceller, waiting, out = EchoCanceller(self.played), list(zip(self.starts, self.sentences)), []
        for number in range(len(self.mic) // CHUNK):
            now = (number + 1) * CHUNK / RATE
            while waiting and waiting[0][0] <= now:
                start, sentence = waiting.pop(0)
                self.played.started((sentence / 32767.0).astype(np.float32), RATE, T0 + start)
            chunk = self.mic[number * CHUNK : (number + 1) * CHUNK].astype(np.int16)
            out.append(Cleaned(chunk, False, False) if number == lose else canceller.clean(chunk, T0 + now))
        return out

    def part(self, chunks: List[Any], from_s: float, to_s: float) -> List[Any]:
        return chunks[int(from_s * RATE) // CHUNK : int(to_s * RATE) // CHUNK]


def _loudness(sound: np.ndarray) -> float:
    return float(np.sqrt(np.mean(sound.astype(np.float64) ** 2)))


def _taken_out_db(scene: _Scene, heard: List[Cleaned], from_s: float, to_s: float) -> float:
    left = np.concatenate([c.sound for c in scene.part(heard, from_s, to_s)])
    return 20 * np.log10(_loudness(scene.mic[int(from_s * RATE) : int(to_s * RATE)]) / _loudness(left))


def test_its_own_voice_is_taken_out_whatever_the_delay_of_each_sentence():
    scene = _Scene()
    heard = scene.hear()
    for start in scene.starts[1:]:
        assert _taken_out_db(scene, heard, start + 0.7, start + 2.9) > 15.0
    while_talking = [c for start in scene.starts for c in scene.part(heard, start + 0.1, start + 2.9)]
    assert np.mean([c.own_voice_only for c in while_talking]) > 0.9


def test_a_person_who_talks_at_the_same_time_stays():
    scene, person = _Scene(), _voice(77, 1.0) * 0.6
    at = scene.starts[2] + 1.4
    scene.add(at, person)
    heard = scene.part(scene.hear(), at, at + 1.0)
    assert np.mean([c.reliable and not c.own_voice_only for c in heard]) > 0.7
    left = np.concatenate([c.sound for c in heard]).astype(np.float64)
    said = person[2000:12000]
    found = int(np.argmax(np.correlate(left, said, mode="valid")))
    assert np.corrcoef(left[found : found + len(said)], said)[0, 1] > 0.9


def test_no_sound_is_dropped_on_the_way_through():
    scene = _Scene()
    heard = scene.part(scene.hear(), scene.starts[1] + 1.0, scene.starts[1] + 2.9)
    assert abs(sum(len(c.sound) for c in heard) - len(heard) * CHUNK) < 240


def test_sound_lost_on_the_way_is_noticed():
    scene = _Scene()
    heard = scene.hear(lose=int((scene.starts[1] + 1.0) * RATE) // CHUNK)
    assert _taken_out_db(scene, heard, scene.starts[2] + 0.7, scene.starts[2] + 2.9) > 15.0


def test_a_filter_that_does_not_fit_says_so():
    scene = _Scene()
    scene.sentences = [_voice(50 + number, 3.0) for number in range(3)]  # something else was really played
    heard = scene.hear()
    late = scene.part(heard, scene.starts[0] + 2.4, scene.starts[0] + 3.0)
    assert not any(c.reliable or c.own_voice_only for c in late)


def test_a_silent_robot_leaves_the_sound_alone():
    scene = _Scene()
    heard = scene.hear()
    for number, chunk in enumerate(scene.part(heard, 0.0, 0.4)):
        assert not chunk.reliable and not chunk.own_voice_only
        assert np.array_equal(chunk.sound, scene.mic[number * CHUNK : (number + 1) * CHUNK].astype(np.int16))


def test_a_sentence_cut_short_is_over_at_once():
    played = PlayedSound()
    played.started(np.ones(48000, dtype=np.float32), 48000, 10.0)
    played.stopped(10.25)
    clip = played.heard_at(10.3)
    assert clip is not None and len(clip.samples) == RATE // 4
    assert played.heard_at(11.5) is None


@pytest.mark.parametrize("rate", [16000, 22050, 48000])
def test_any_sample_rate_ends_up_on_the_clock_of_the_microphone(rate):
    played = PlayedSound()
    played.started(np.sin(2 * np.pi * 440 * np.arange(rate) / rate).astype(np.float32), rate, 0.5)
    samples = played.heard_at(1.0).samples
    assert len(samples) == RATE
    assert np.allclose(samples[2000:4000], 32767 * np.sin(2 * np.pi * 440 * np.arange(2000, 4000) / RATE), atol=700)
