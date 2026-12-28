"""The wake word while the robot thinks or talks: the old answer ends, and the new sentence is waited for."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any, List

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pytest

from modules.gateway.services.bootstrap_ai import _wire_ears
from modules.voice.speak.services.pcm import PCM
from modules.voice.speak.services.player import AudioPlayer
from modules.voice.speech.services.ears import Ears
from modules.voice.wakeword.xWakewordService import WakewordService


@pytest.fixture
def service(monkeypatch) -> Any:
    service = object.__new__(WakewordService)
    service._lock, service._stop_event = threading.Lock(), threading.Event()
    service._active_window, service._window_number, service._last_trigger_ts = False, 0, 0.0
    service._heard_at = 0.0
    service._speak_service = SimpleNamespace(saying="")
    service.detector = SimpleNamespace(cfg=SimpleNamespace(cooldown_sec=0.05))
    service.done = []
    service.actions = SimpleNamespace(
        interrupt_robot_speech=lambda: service.done.append("quiet"),
        emit_event=lambda *_: None,
        start_speech=lambda wakeword, heard_at: service.done.append("listen"),
        stop_speech=lambda: service.done.append("stop"),
        has_final_speech=lambda *_: False,
        listen_window_sec=0.4,
        min_listen_before_final_sec=0.0,
        vad_enabled=False,
        stop_on_final=True,
        poll_interval_ms=10,
    )
    yield service
    service._stop_event.set()


def test_the_wake_word_works_again_while_the_robot_still_listens(service):
    service._on_wakeword("hey mycroft")
    time.sleep(0.1)
    service._on_wakeword("hey mycroft")
    time.sleep(0.15)
    assert service.done.count("listen") == 2 and service._active_window
    time.sleep(0.5)
    assert service.done.count("stop") == 1 and not service._active_window  # the first window did not end the second


def test_one_wake_word_counts_once(service):
    service.detector.cfg.cooldown_sec = 2.0
    for _ in range(5):
        service._on_wakeword("hey mycroft")
    assert service.done.count("quiet") == 1


def test_the_robot_does_not_call_itself(service):
    service._speak_service.saying = "Bana Hey Mycroft diyebilirsin."
    service._on_wakeword("hey mycroft")
    assert service.done == []


@pytest.fixture
def player(monkeypatch) -> Any:
    player = AudioPlayer({})
    yield player
    player.keep_quiet(0.0)


def test_nothing_is_played_while_somebody_has_the_floor(player, monkeypatch):
    monkeypatch.setattr(player, "_ensure_backends", lambda: pytest.fail("the robot would have talked"))
    player.keep_quiet(5.0)
    assert player.is_stopped
    assert player.play_blocking(PCM(data=np.zeros(22050, dtype=np.float32), samplerate=22050, channels=1)) == 0.0
    player.keep_quiet(0.0)
    assert not player.is_quiet


def test_everybody_learns_that_the_robot_was_called():
    done: List[Any] = []
    ears = Ears(needs_wakeword=True)
    speech = SimpleNamespace(ears=ears, on_stop_word=None)
    brain = SimpleNamespace(called=lambda *told: done.append(told), obey_stop_word=lambda _text: None)
    speak = SimpleNamespace(keep_quiet=lambda seconds: done.append(seconds))
    learner = SimpleNamespace(somebody_talks=lambda: done.append("no learning now"))
    agent = SimpleNamespace(memory_consolidator=learner)
    _wire_ears({"speech": speech, "speak": speak, "autonomy": SimpleNamespace(brain=brain), "agent_core": agent})
    ears.call()
    ears.understood()
    assert done == [ears.longest_s, (True, False), "no learning now", 0.0, (False, True), "no learning now"]
    assert speech.on_stop_word is brain.obey_stop_word


def test_the_brain_gives_up_its_answer():
    from unittest.mock import MagicMock

    from modules.autonomy.services.brain import AutonomyBrain

    brain = AutonomyBrain({"llm": {"enabled": False}})
    brain.client, brain.agent = MagicMock(), MagicMock()
    brain._active_speech_req_id, brain._speech_busy = "old", True
    brain.called(True, False)
    assert brain._active_speech_req_id == "" and not brain._speech_busy
    brain.agent.drop_answer.assert_called_once_with("wake word")
    assert brain._person_is_talking()
    brain.called(False, False)
    assert not brain._person_is_talking()
    brain.spinal_cord = MagicMock()
    brain.obey_stop_word("dur")
    assert brain.spinal_cord.observe_voice_emergency.called or brain.client.stop_motion.called
    assert brain.agent.drop_answer.call_count == 2


def test_the_interrupt_route_cancels_the_thinking_too():
    from modules.agent_core.api.core import get_core_router

    cancelled: List[str] = []
    agent = SimpleNamespace(
        speech_arbiter=SimpleNamespace(queue_size=lambda: 2),
        drop_answer=lambda reason: cancelled.append(reason) or True,
    )
    app = FastAPI()
    app.include_router(get_core_router(agent))
    answer = TestClient(app).post("/speech/interrupt").json()
    assert answer == {"ok": True, "turn_cancelled": True, "cleared": 2} and cancelled == ["speech_interrupt"]
