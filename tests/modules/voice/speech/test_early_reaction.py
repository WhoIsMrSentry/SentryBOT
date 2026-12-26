"""What the rest of the robot learns while somebody is still talking, and what is held back while the robot talks."""
from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any, List

from fastapi import FastAPI
import pytest

from modules.voice.speech.api import router as speech_api
from modules.voice.speech.services.recognizer import RecognitionResult
from modules.voice.speech.xSpeechService import SpeechService


@pytest.fixture
def ears(monkeypatch: pytest.MonkeyPatch) -> Any:
    events: List[str] = []
    voices: List[bool] = []
    heard: List[tuple] = []
    service = SpeechService()
    service.ears.needs_wakeword = False  # what happens before the wake word is tested in test_ears.py
    monkeypatch.setattr(speech_api, "_push_interaction_event", lambda name, _data=None: events.append(name))
    monkeypatch.setattr(speech_api, "_show_subtitle", lambda text, _s: events.append(f"subtitle {text}"))
    speech_api.set_speech_listener(lambda text, lang, ts, voice_speaker: heard.append((text, ts)), on_voice=voices.append)
    FastAPI().include_router(speech_api.get_router(service))
    yield SimpleNamespace(service=service, events=events, voices=voices, heard=heard)
    speech_api.set_speech_listener(None)
    service.stop()


def _told() -> None:
    speech_api._TELL.submit(lambda: None).result(timeout=2.0)


def _say(ears: Any, *results: RecognitionResult) -> None:
    ears.service.recognizer = SimpleNamespace(
        run=lambda _stream: iter(results), status=lambda: {"ok": True, "language": "tr"}, request_reset=lambda **_k: None
    )
    ears.service._audio_router = SimpleNamespace(
        get_capture=lambda: SimpleNamespace(stream=lambda stop_event: iter(()))
    )
    ears.service.start()
    _told()


def test_a_voice_is_shown_at_once_and_taken_back_when_it_was_nothing(ears):
    ears.service._on_turn_cue({"suggested_cue": "speech_started"})
    ears.service._on_turn_cue({"suggested_cue": "speech_dropped"})
    _told()
    assert ears.voices == [True, False]
    assert ears.events == ["speech.user_started", "speech.end"]


def test_nobody_is_announced_while_the_robot_itself_talks(ears):
    ears.service.set_stt_suppressed(True)
    ears.service._on_turn_cue({"suggested_cue": "speech_started"})
    _told()
    assert ears.voices == []


def test_words_known_so_far_are_shown_but_not_answered(ears):
    ears.service._hand_over(RecognitionResult("yarın hava güzel olursa ve", False, language="tr"))
    _told()
    assert ears.events == ["subtitle yarın hava güzel olursa ve"]
    assert ears.heard == []


def test_the_brain_learns_when_the_speaker_stopped_and_whose_voice_it_was(ears, monkeypatch):
    prints: List[bytes] = []
    monkeypatch.setattr("modules.voice.speech.xSpeechService.compute_voice_speaker_hint", lambda pcm: prints.append(pcm))
    ended = time.time() - 0.9
    _say(ears, RecognitionResult("bugün hava nasıl", True, 0.9, "tr", ended_at=ended, pcm=b"\x05\x00" * 900))
    deadline = time.time() + 2.0
    while not ears.heard and time.time() < deadline:
        time.sleep(0.01)
    assert ears.heard == [("bugün hava nasıl", ended)]
    assert prints == [b"\x05\x00" * 900]
    assert "speech.start" in ears.events


def test_only_the_stop_word_gets_through_while_the_robot_talks(ears):
    ears.service.set_stt_suppressed(True, ttl_s=30.0)
    _say(ears, RecognitionResult("bugün hava nasıl", True, 0.9, "tr"), RecognitionResult("dur", True, 0.9, "tr"))
    deadline = time.time() + 2.0
    while not ears.heard and time.time() < deadline:
        time.sleep(0.01)
    assert [text for text, _ in ears.heard] == ["dur"]


def test_the_head_nods_where_it_already_looks(ears):
    moves: List[dict] = []
    ears.service.attach_head_arbiter(
        SimpleNamespace(current_position={"pan": 40.0, "tilt": 85.0}, move=lambda **kw: moves.append(kw))
    )
    ears.service._nod_go_on()
    assert (moves[0]["pan"], moves[0]["tilt"]) == (40.0, 89.0)
