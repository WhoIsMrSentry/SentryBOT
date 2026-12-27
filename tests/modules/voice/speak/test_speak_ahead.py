"""Sentences follow each other without a gap: the next one is voiced while the one before it plays."""
from __future__ import annotations

import threading
import time
from typing import Any, List

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.voice.speak.api.router import get_router
from modules.voice.speak.services.pcm import PCM
from modules.voice.speak.xSpeakService import SpeakService

LONG = "Bugün hava çok güzel olduğu için dışarı çıkıp parkta uzun uzun yürüdüm, sonra da eve dönüp biraz dinlendim."


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> Any:
    svc = SpeakService()
    svc.log: List[Any] = []
    svc.play_s = 0.15

    def synthesize(text: str, overrides: Any = None) -> PCM:
        svc.log.append(("voice", text))
        time.sleep(0.05)
        return PCM(data=np.zeros(100, dtype=np.float32), samplerate=22050, channels=1)

    def play(_pcm: PCM) -> float:
        svc.log.append(("play", time.monotonic()))
        svc.player.clear_stop() if hasattr(svc.player, "clear_stop") else None
        time.sleep(svc.play_s)
        svc.log.append(("silence", time.monotonic()))
        return svc.play_s

    monkeypatch.setattr(svc.tts, "synthesize", synthesize)
    monkeypatch.setattr(svc.player, "play_blocking", play)
    monkeypatch.setattr(svc, "_expression_event", lambda *_a, **_k: None)
    monkeypatch.setattr(svc.lcd_sync, "begin_utterance", lambda *_a, **_k: None)
    return svc


@pytest.fixture
def api(service: Any) -> TestClient:
    app = FastAPI()
    app.include_router(get_router(service))
    return TestClient(app)


def test_a_prepared_sentence_is_not_voiced_again(service: Any) -> None:
    how = {"tone": {"rate": 180}, "language": "tr", "voice": "tr"}
    assert service.prepare(LONG, **how) == {"ok": True}
    assert service.speak(LONG, **how)["ok"]
    assert [kind for kind, _ in service.log] == ["voice", "play", "silence"]


def test_another_voice_is_another_sentence(service: Any) -> None:
    service.prepare(LONG, voice="tr")
    service.speak(LONG, voice="glados")
    assert [kind for kind, _ in service.log].count("voice") == 2


def test_stop_forgets_what_was_prepared(service: Any) -> None:
    service.prepare(LONG)
    service.stop()
    service.speak(LONG)
    assert [kind for kind, _ in service.log].count("voice") == 2


def test_no_gap_between_the_sentences_of_one_text(service: Any, api: TestClient) -> None:
    job = api.post("/speak/say_stream", json={"text": "Birinci cümle bu. İkinci cümle de bu. Üçüncüsü ise bu."}).json()
    done = api.get(f"/speak/jobs/{job['job_id']}", params={"wait_s": 5}).json()["job"]
    assert done["status"] == "done" and done["done_chunks"] == 3
    marks = [at for kind, at in service.log if kind in ("play", "silence")]
    assert marks[2] - marks[1] < 0.04 and marks[4] - marks[3] < 0.04  # voicing alone takes 0.05 s
    assert [kind for kind, _ in service.log].count("voice") == 3


def test_prepare_route_voices_only_the_first_part(service: Any, api: TestClient) -> None:
    assert api.post("/speak/prepare", json={"text": "Birinci cümle bu. İkinci cümle de bu."}).json() == {"ok": True}
    assert service.log == [("voice", "Birinci cümle bu.")]
    assert api.post("/speak/prepare", json={"text": "🤞"}).json()["skipped"]


def test_waiting_for_a_job_ends_with_the_job(service: Any, api: TestClient) -> None:
    job = api.post("/speak/say_stream", json={"text": "Kısa bir söz."}).json()
    api.get(f"/speak/jobs/{job['job_id']}", params={"wait_s": 5})
    ended = [at for kind, at in service.log if kind == "silence"][-1]
    assert time.monotonic() - ended < 0.1


def test_waiting_word_is_dropped_when_the_answer_is_first() -> None:
    from modules.agent_core.services.waiting_word import WaitingWord

    said: List[str] = []
    word = WaitingWord(lambda: said.append("hmm"), lambda: said.append("back"), 0.05)
    word.answered()
    word.answered()
    time.sleep(0.1)
    assert said == ["back"]

    spoken = threading.Event()
    WaitingWord(spoken.set, lambda: None, 0.02)
    assert spoken.wait(1.0)


def test_an_answer_begins_with_a_whole_sentence_while_the_waiting_word_is_heard():
    """ "... spesifik bir kitap," and then "proje veya yarışma ..." sounded cut, and was not a moment sooner."""
    from types import SimpleNamespace

    from modules.agent_core.services.agent_streaming import AgentStreamingMixin

    agent = AgentStreamingMixin()
    assert agent._may_begin_with_a_clause()
    agent._turn_waiting_word = SimpleNamespace(is_heard=True)
    assert not agent._may_begin_with_a_clause()
    agent._turn_waiting_word = SimpleNamespace(is_heard=False)
    assert agent._may_begin_with_a_clause()


def test_the_waiting_word_knows_that_it_is_being_said():
    from modules.agent_core.services.waiting_word import WaitingWord

    spoken = threading.Event()
    word = WaitingWord(spoken.set, lambda: None, 0.05)
    assert not word.is_heard
    assert spoken.wait(2.0) and word.is_heard


@pytest.mark.parametrize(
    "written, spoken, rest",
    [
        ("Anıtkabir, Ankara'nın Çankaya", [], "Anıtkabir, Ankara'nın Çankaya"),  # one word alone sounds cut
        ("Anıtkabir, Ankara'nın Çankaya ilçesinde, müzesi", ["Anıtkabir, Ankara'nın Çankaya ilçesinde,"], "müzesi"),
        ("Bugün hava güneşli, dışarı", ["Bugün hava güneşli,"], "dışarı"),
        ("Tamam! Işıkları", ["Tamam!"], "Işıkları"),
    ],
)
def test_the_first_piece_of_an_answer_is_more_than_a_word(written, spoken, rest):
    from modules.agent_core.services.agent_streaming import AgentStreamingMixin

    assert AgentStreamingMixin()._extract_ready_sentences(written, is_first_chunk=True) == (spoken, rest)


@pytest.mark.parametrize("answer", [
    ["Şu an saat 17:23.", "Geç oldu."],
    ["Dışarısı 36.4 derece, rüzgâr 3,5 metre.", "Sıcak!"],
    ["Bu ev 3. katta ve 27. yüzyıldan kalma.", "Çok eski."],
    ["Fiyatı 1.500 lira."],
    ["Toplantı 27.12.2026 günü saat 5'te…", "Unutma!"],
    ["Sen 7. Ben 9.", "Peki?"],
])
def test_numbers_are_spoken_in_one_piece(answer):
    """The model writes letter by letter: "17:" alone was spoken as an end, then "23" as a new sentence."""
    from modules.agent_core.services.agent_streaming import AgentStreamingMixin
    from modules.agent_core.services.speech_arbiter import split_sentences

    pieces, waiting = [], ""
    for letter in " ".join(answer):
        ready, waiting = AgentStreamingMixin()._extract_ready_sentences(waiting + letter, is_first_chunk=False)
        pieces += ready
    pieces += [waiting.strip()] if waiting.strip() else []
    if answer[0].startswith("Sen"):
        assert pieces == ["Sen 7.", "Ben 9.", "Peki?"]
    else:
        assert pieces == answer == split_sentences(" ".join(answer))


@pytest.mark.parametrize("beginning", ["Şu an saat 17:23", "Bugün en çok 36.4", "Bugün tam olarak 3,5"])
def test_the_first_piece_does_not_end_in_a_number(beginning):
    from modules.agent_core.services.agent_streaming import AgentStreamingMixin

    for end in range(1, len(beginning) + 1):
        assert AgentStreamingMixin()._extract_ready_sentences(beginning[:end], is_first_chunk=True)[0] == []
