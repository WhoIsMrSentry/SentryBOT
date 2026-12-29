"""Turkish on the robot itself: when its own text counts, when the online service is asked, and what is left without it."""
from __future__ import annotations

import importlib.util
import time
from concurrent.futures import Future
from typing import Any, List

import numpy as np
import pytest

from modules.voice.speech.services import local_stt
from modules.voice.speech.services.listening import Listening, ListeningConfig
from modules.voice.speech.services.local_stt import LocalConfig, LocalStt, LocalText
from modules.voice.speech.services.recognizer import Recognizer
from modules.common.spoken_numbers import with_digits
from modules.voice.speech.services.turn_taking import DynamicTurnTakingEngine

PCM = b"\x00\x01" * 8000


def _heard(text: str, confidence: float) -> "Future[LocalText]":
    done: "Future[LocalText]" = Future()
    done.set_result(LocalText(text, confidence))
    return done


class _Online:
    def __init__(self, text: str, language: str = "tr", needs_s: float = 0.0) -> None:
        self.text, self.language, self.needs_s, self.asked = text, language, needs_s, 0

    def __call__(self, _pcm: bytes, timeout_s: float = 7.5, **_opinion: Any) -> tuple[str, str]:
        self.asked += 1
        time.sleep(min(self.needs_s, timeout_s))
        return (self.text if self.needs_s <= timeout_s else ""), self.language


def _recognizer(online: Any, **local: Any) -> Recognizer:
    rec = Recognizer({"language": "tr", "local": {"online_patience_s": 0.1, "head_start_s": 0.05, **local}})
    rec.recognize_pcm = online  # type: ignore[method-assign]
    return rec


@pytest.mark.parametrize(
    "own, online, understood, asked",
    [
        (("ışıkları kapat", -0.2), _Online("ışıkları kapa"), "ışıkları kapat", 0),
        (("tuis falan mıyım", -1.1), _Online("tell me a story", "en"), "tell me a story", 1),
        (("müziği biraz kız", -0.6), _Online("müziği biraz kıs"), "müziği biraz kıs", 1),
        (("saat kaç", -0.6), _Online(""), "saat kaç", 1),
        (("hışırtı", -1.6), _Online(""), "", 1),
    ],
)
def test_who_is_believed(own, online, understood, asked):
    assert _recognizer(online)._understand(PCM, _heard(*own))[0] == understood
    assert online.asked == asked


@pytest.mark.parametrize("heard", ["dur", "emen dur", "yemen dür"])
def test_the_stop_word_never_waits_for_the_network(heard):
    online = _Online("", needs_s=1.0)
    assert _recognizer(online)._understand(PCM, _heard(heard, -1.7)) == ("dur", "tr")
    assert online.asked == 0


def test_a_word_that_only_ends_like_the_stop_word_is_no_stop():
    assert _recognizer(_Online("ne durumdasın"))._understand(PCM, _heard("ne durum", -1.0))[0] == "ne durumdasın"


def test_a_dead_network_costs_time_only_once():
    online = _Online("geç kaldı", needs_s=9.0)
    rec = _recognizer(online)
    began = time.monotonic()
    assert rec._understand(PCM, _heard("raft saat kaç", 0.0))[0] == "saat kaç"  # the end of "Mycroft"
    texts = [rec._understand(PCM, _heard("saat kaç", -0.6))[0] for _ in range(5)]
    assert texts == ["saat kaç"] * 5
    assert online.asked == 1 and time.monotonic() - began < 0.5


def test_without_a_local_model_everything_is_asked_online():
    online = _Online("saat kaç")
    assert _recognizer(online)._understand(PCM, None) == ("saat kaç", "tr")


def test_a_reader_that_fails_does_not_make_the_robot_deaf():
    broken: "Future[LocalText]" = Future()
    broken.set_exception(RuntimeError("model gone"))
    assert _recognizer(_Online("saat kaç"))._understand(PCM, broken)[0] == "saat kaç"


@pytest.mark.parametrize(
    "cfg, language, reason",
    [
        ({"engine": "off"}, "tr", "switched off"),
        ({"engine": "auto"}, "en", "only knows Turkish"),
        ({"engine": "auto", "model_dir": "models/not-there"}, "tr", "missing in"),
    ],
)
def test_it_says_why_it_is_not_used(monkeypatch, cfg, language, reason):
    monkeypatch.setattr(local_stt.importlib.util, "find_spec", lambda _name: object())
    local = LocalStt(LocalConfig.read(cfg), language=language)
    local.prepare()
    assert reason in local.state() and local.open() is None


class _Reader:
    def __init__(self) -> None:
        self.pcm, self.asked_at = b"", []  # type: bytes, List[int]

    def feed(self, pcm: bytes, _samplerate: int) -> None:
        self.pcm += pcm

    def text(self) -> "Future[LocalText]":
        self.asked_at.append(len(self.pcm))
        return _heard("tamam", 0.0)


def _listen(open_reader: Any, *parts: tuple[bool, float]) -> List[bytes]:
    session = Listening(
        ListeningConfig(),
        DynamicTurnTakingEngine(min_speech_duration_s=0.15, end_of_turn_silence_s=0.3, max_turn_timeout_s=15.0),
        lambda _pcm, heard: (heard.result().text if heard else "çevrimiçi", "tr"),
        cue=lambda _cue: None,
        on_partial=lambda _text, _language: None,
        open_reader=open_reader,
    )
    got = []
    try:
        for number, (voice, seconds) in enumerate(parts, start=1):
            for _ in range(int(seconds / 0.03)):
                session.hear(np.full(480, number, dtype="<i2").tobytes(), 2000.0 if voice else 0.0, voice, False)
                time.sleep(0.002)
                got += [s.pcm for s in session.sentences()]
        got += [s.pcm for s in session.finish()]
    finally:
        session.close()
    return got


def test_the_reader_hears_all_of_the_sentence_and_goes_on_after_a_pause():
    readers: List[_Reader] = []
    sentences = _listen(lambda: readers.append(_Reader()) or readers[-1], (False, 0.6), (True, 0.9), (False, 0.39), (True, 0.9), (False, 1.5))
    assert len(sentences) == len(readers) == 1
    assert len(readers[0].asked_at) == 2  # at the pause, and at the end
    assert readers[0].pcm.startswith(sentences[0]) or sentences[0].startswith(readers[0].pcm)
    assert readers[0].asked_at[-1] == len(sentences[0])


def test_a_click_does_not_wake_the_model():
    readers: List[_Reader] = []
    assert _listen(lambda: readers.append(_Reader()) or readers[-1], (False, 0.6), (True, 0.06), (False, 1.5)) == []
    assert readers == []


def test_a_model_that_is_ready_late_gets_the_beginning_too():
    late = _Reader()
    tries: List[int] = []
    sentences = _listen(lambda: tries.append(1) or (late if len(tries) > 10 else None), (True, 0.9), (False, 1.5))
    assert len(sentences) == 1 and late.asked_at[-1] == len(sentences[0])


@pytest.mark.parametrize(
    "said, written",
    [
        ("kafanı otuz beş derece sola çevir", "kafanı 35 derece sola çevir"),
        ("yüz yirmi derece dön", "120 derece dön"),
        ("iki yüz saniye bekle", "200 saniye bekle"),
        ("bana bir masal anlat", "bana bir masal anlat"),
        ("yüzüme bak kim yedi", "yüzüme bak kim yedi"),
    ],
)
def test_numbers_with_a_unit_become_digits(said, written):
    assert with_digits(said) == written


def test_the_real_model_stays_silent_when_there_is_only_noise():
    cfg = LocalConfig(engine="auto")
    if importlib.util.find_spec("sherpa_onnx") is None or local_stt.missing_parts(cfg):
        pytest.skip("speech model not installed")
    reader = local_stt.LocalModel(cfg)
    ear = local_stt.LocalReader(reader)
    noise = np.random.default_rng(0).normal(0, 1500, 32000).astype("<i2")
    ear.feed(noise.tobytes(), 16000)
    assert ear.text().result(timeout=20).text == ""
    reader.thread.shutdown()
