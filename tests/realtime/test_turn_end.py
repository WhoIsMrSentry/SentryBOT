"""When a spoken sentence ends: a thinking pause must not cut it, noise and a slow network must not deafen the robot.

Sound is synthetic and plays 10 times faster than real time; every transcriber delay is scaled the same way.
"""
from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any, Iterator, List, Tuple

import numpy as np
import pytest

from modules.voice.speech.services import online_stt
from modules.voice.speech.services.listening import load_language_tools
from modules.voice.speech.services.recognizer import Recognizer
from modules.voice.speech.services.stt_language import is_clearly
from modules.voice.speech.services.turn_text import sentence_state

SPEEDUP = 10.0
RATE = 16000
FRAME_S = 0.03
_rng = np.random.default_rng(7)


def sound(seconds: float, level: float, noise: float = 0.0) -> List[bytes]:
    """`level` and `noise` are mean absolute amplitudes, the unit of `silence_threshold`."""
    n = int(RATE * FRAME_S)
    frames = []
    for i in range(int(round(seconds / FRAME_S))):
        t = (np.arange(n) + i * n) / RATE
        voice = np.sin(2 * np.pi * 180.0 * t) * level * np.pi / 2
        hiss = _rng.normal(0.0, max(noise, 1e-6) * 1.2533, n)
        frames.append(np.clip(voice + hiss, -32768, 32767).astype("<i2").tobytes())
    return frames


class Room:
    """Plays sound to the real recognizer and remembers when each piece ended."""

    def __init__(self, answers: Any, *, stt_s: float = 0.4, **cfg: Any) -> None:
        self.calls: List[float] = []
        self.answers = answers
        self.stt_s = stt_s
        self.played_s = 0.0
        self.frame_gaps: List[float] = []
        self.cues: List[Tuple[float, str]] = []
        self.rec = Recognizer(
            {"language": "tr", "samplerate": RATE, "channels": 1, "silence_threshold": 130.0, **cfg},
            on_turn_cue=lambda cue: self.cues.append((self.played_s, str(cue.get("suggested_cue")))),
        )
        self.rec._ensure_model = lambda: None  # type: ignore[method-assign]
        self.rec.recognize_pcm = self._transcribe  # type: ignore[method-assign]

    def _transcribe(self, pcm: bytes) -> Tuple[str, str]:
        seconds = len(pcm) / (2.0 * RATE)
        self.calls.append(seconds)
        time.sleep(self.stt_s / SPEEDUP)
        text = self.answers(seconds) if callable(self.answers) else self.answers
        return text, "tr"

    def _stream(self, frames: List[bytes]) -> Iterator[bytes]:
        last = time.perf_counter()
        started = last
        for i, frame in enumerate(frames):
            due = started + i * FRAME_S / SPEEDUP
            time.sleep(max(0.0, due - time.perf_counter()))
            now = time.perf_counter()
            self.frame_gaps.append(now - last)
            last = now
            self.played_s += FRAME_S
            yield frame

    def play(self, *parts: List[bytes]) -> List[Tuple[float, Any]]:
        """Final sentences as (seconds of sound played when it came, result)."""
        frames = [f for part in parts for f in part]
        return [(self.played_s, r) for r in self.rec.run(self._stream(frames)) if r.is_final]


def test_half_second_pause_stays_one_sentence():
    room = Room(lambda s: "bana yarın sabah için alarm kur" if s > 2.0 else "bana yarın sabah")
    heard = room.play(sound(1.0, 1500), sound(0.5, 0), sound(1.0, 1500), sound(2.0, 0))
    assert [r.text for _, r in heard] == ["bana yarın sabah için alarm kur"]


def test_unfinished_sentence_gets_more_time_to_think():
    room = Room(lambda s: "yarın hava güzel olursa ve vaktim kalırsa gidelim" if s > 2.6 else "yarın hava güzel olursa ve")
    heard = room.play(sound(1.0, 1500), sound(1.1, 0), sound(1.0, 1500), sound(2.0, 0))
    assert len(heard) == 1
    assert heard[0][1].text.endswith("gidelim")


def test_finished_sentence_is_passed_on_quickly():
    room = Room("ışıkları kırmızı yap", stt_s=0.3)
    heard = room.play(sound(1.2, 1500), sound(2.0, 0))
    assert len(heard) == 1
    assert heard[0][0] - 1.2 <= 0.8


def test_dur_does_not_wait_for_the_pause():
    room = Room("dur", stt_s=0.1)
    heard = room.play(sound(0.35, 1500), sound(2.0, 0))
    assert [r.text for _, r in heard] == ["dur"]
    assert heard[0][0] - 0.35 <= 0.55


def test_room_noise_above_the_old_threshold_does_not_deafen_the_robot():
    room = Room("beni duyuyor musun")
    quiet_fan = sound(4.0, 0, noise=145)
    heard = room.play(quiet_fan, sound(1.2, 1500, noise=145), sound(3.0, 0, noise=145))
    texts = [(at, r.text) for at, r in heard]
    assert texts, "the sentence never came out of the noise"
    assert texts[-1][0] - 5.2 <= 1.2


def test_listening_goes_on_while_a_slow_network_transcribes():
    room = Room(lambda s: "bugün hava nasıl", stt_s=3.0)
    heard = room.play(sound(1.0, 1500), sound(2.0, 0), sound(1.0, 1500), sound(6.0, 0))
    assert len(heard) == 2
    assert max(room.frame_gaps) < 0.1, "the microphone was not read while the text was awaited"


def test_result_knows_when_the_speaker_stopped():
    room = Room("bugün hava nasıl", stt_s=0.5)
    silent_since = []
    for result in room.rec.run(room._stream(sound(1.0, 1500) + sound(1.5, 0))):
        silent_since.append(room.played_s - (time.time() - result.ended_at))  # on the clock of the sound
    assert silent_since == [pytest.approx(1.0, abs=0.1)]


def test_robot_notices_speech_long_before_the_sentence_ends():
    room = Room("bu uzun bir cümle")
    room.play(sound(1.0, 0), sound(2.0, 1500), sound(1.5, 0))
    started = [at for at, cue in room.cues if cue == "speech_started"]
    assert len(started) == 1
    assert started[0] - 1.0 <= 0.35


def test_language_tools_are_loaded_before_the_first_sentence():
    load_language_tools()
    started = time.perf_counter()
    assert sentence_state("yarın hava güzel olursa ve") == "unfinished"
    assert is_clearly("bugün hava nasıl olacak", "tr")
    assert time.perf_counter() - started < 0.1


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(online_stt, "sr", SimpleNamespace(AudioData=lambda pcm, **_k: SimpleNamespace(pcm=pcm)))
    monkeypatch.setattr(online_stt, "_recognizer", object())
    load_language_tools()  # a listening robot has done this already

    def ask(turkish: Tuple[float, str], english: Tuple[float, str]) -> Tuple[str, str, float]:
        def fake(_audio: Any, tag: str) -> Tuple[str, str]:
            delay, text = turkish if tag.startswith("tr") else english
            time.sleep(delay)
            return text, tag

        monkeypatch.setattr(online_stt, "transcribe_single_language", fake)
        started = time.perf_counter()
        text, lang = online_stt.transcribe_google_multilang(b"\x01\x00" * 4000, languages=["tr", "en"], default_lang="tr")
        return text, lang, time.perf_counter() - started

    return ask


def test_clear_turkish_does_not_wait_for_the_english_guess(google):
    text, lang, took = google((0.05, "bugün hava nasıl olacak"), (1.5, "boogie on have a nasal"))
    assert (text, lang) == ("bugün hava nasıl olacak", "tr")
    assert took < 0.4


def test_english_speech_still_wins_over_a_garbled_turkish_guess(google):
    text, lang, took = google((0.05, "vat is dı vedır"), (0.25, "what is the weather today"))
    assert (text, lang) == ("what is the weather today", "en")
    assert took < 1.0


def test_silent_second_language_is_not_awaited_to_the_end(google):
    text, _lang, took = google((0.05, "tamam"), (3.0, "tamam"))
    assert text == "tamam"
    assert took < 1.0
