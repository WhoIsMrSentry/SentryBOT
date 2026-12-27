"""The brain loop decides; it never waits for the LLM, a service, a servo or a scene."""
from __future__ import annotations

import threading
import time
import traceback
from typing import Any, Callable, Dict, List

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
import requests

from modules.autonomy.api.router import get_router

HUNG_LLM_S = 40.0


def _person(sim: Any, name: str) -> None:
    sim.responses["/results/latest"] = {
        "results": [{"name": name, "label": "person", "distance_m": 1.0, "confidence": 0.9}]
    }
    sim.responses["/context/latest"] = {
        "available": True,
        "context": {
            "summary": "a person at the desk",
            "importance_score": 0.9,
            "people": [{"name": name, "emotion": "joy"}],
        },
    }


def _sound(sim: Any) -> None:
    sim.responses["/speech/direction"] = {"angle": 40.0, "fresh": True, "ts": time.time()}


SITUATIONS: Dict[str, Callable[[Any, Any], Any]] = {
    "idle": lambda sim, brain: None,
    "question": lambda sim, brain: sim.say("Bugün hava nasıl olacak?"),
    "guest": lambda sim, brain: _person(sim, "Ali"),
    "owner": lambda sim, brain: _person(sim, "Emir"),
    "sound": lambda sim, brain: _sound(sim),
    "lonely": lambda sim, brain: brain.state.update(last_interaction=time.time() - 4000),
    "falling_asleep": lambda sim, brain: sim.responses.update({"/state/get": {"operational": "sleep"}}),
}


def _record_waits(brain: Any, monkeypatch: pytest.MonkeyPatch) -> List[str]:
    """Every web request or sleep made by the brain thread itself."""
    waits: List[str] = []
    request, sleep = requests.Session.request, time.sleep

    def caller() -> str:
        return " > ".join(f.name for f in traceback.extract_stack()[:-2] if "autonomy" in f.filename)

    def watched_request(self: Any, method: str, url: str, **kwargs: Any) -> Any:
        if threading.current_thread() is brain.thread:
            waits.append(f"{url} from {caller()}")
        return request(self, method, url, **kwargs)

    def watched_sleep(seconds: float) -> None:
        if threading.current_thread() is brain.thread:
            waits.append(f"sleep({seconds}) from {caller()}")
        sleep(seconds)

    monkeypatch.setattr(requests.Session, "request", watched_request)
    monkeypatch.setattr(time, "sleep", watched_sleep)
    return waits


@pytest.mark.parametrize("situation", sorted(SITUATIONS))
def test_loop_keeps_its_pace_while_the_llm_hangs(situation, sim, make_brain, loop_probe, monkeypatch):
    brain = make_brain()
    sim.llm_delay_s, sim.latency_s = HUNG_LLM_S, 0.02
    probe, waits = loop_probe(brain), _record_waits(brain, monkeypatch)
    brain.start()
    assert sim.wait_for(lambda: len(probe.ends) >= 2, 10.0)
    waits.clear()
    probe.restart()
    SITUATIONS[situation](sim, brain)
    sim.wait_for(lambda: False, 6.0)
    assert waits == []
    assert probe.rate_hz() >= 10.0
    assert probe.longest_gap_s() < 0.2
    assert len(probe.thoughts) >= 8  # it still thinks, not only ticks


def test_loop_keeps_its_pace_when_every_service_is_slow(sim, make_brain, loop_probe):
    brain = make_brain()
    probe = loop_probe(brain)
    brain.start()
    assert sim.wait_for(lambda: len(probe.ends) >= 2, 10.0)
    sim.latency_s = 0.7
    probe.restart()
    _person(sim, "Ali")
    sim.wait_for(lambda: False, 5.0)
    assert probe.rate_hz() >= 10.0
    assert probe.longest_gap_s() < 0.2


def test_stop_word_works_while_an_answer_hangs(sim, make_brain):
    sim.llm_delay_s = HUNG_LLM_S
    brain = make_brain()
    brain.system1_engine.decide("merhaba")
    brain.start()
    brain.hear("Bana uzun bir hikâye anlat", "tr", ts=time.time())
    assert sim.wait_for(lambda: sim.select("/api/chat"), 5.0)
    said_at = time.time()
    brain.hear("Dur!", "tr", ts=said_at)
    stops = lambda: [h for h in sim.esp_commands("drive") if not h.body.get("value")]  # noqa: E731
    assert sim.wait_for(stops, 1.0), "no stop command reached the ESP"
    assert stops()[0].at - said_at < 0.1


def test_a_camera_event_is_answered_before_the_next_poll(sim, make_brain):
    brain = make_brain()
    brain.start()
    assert sim.wait_for(lambda: sim.select("/results/latest"), 5.0)
    time.sleep(1.2)  # the next regular look is still seconds away
    _person(sim, "Emir")
    seen_at = time.time()
    brain.perceive("owner_seen", {"name": "Emir"})
    greeted = lambda: [h for h in sim.select("/interactions/event") if h.body.get("type") == "vision.person"]  # noqa: E731
    assert sim.wait_for(greeted, 1.0), "the owner was not noticed"
    assert greeted()[0].at - seen_at < 0.5


def test_the_speech_route_does_not_wait_for_the_answer(sim, make_brain):
    sim.llm_delay_s = HUNG_LLM_S
    brain = make_brain()
    brain.start()
    app = FastAPI()
    app.include_router(get_router(brain))
    asked_at = time.time()
    reply = TestClient(app).post("/autonomy/speech", json={"text": "Bana bir masal anlat", "language": "tr", "final": True})
    assert reply.json() == {"ok": True, "handled": True}
    assert time.time() - asked_at < 0.5
    assert sim.wait_for(lambda: sim.select("/api/chat"), 5.0)
    stages = brain.get_state_snapshot()["telemetry"]["last_turn_ms"]
    assert 0.0 <= stages["speech.answering"] <= stages["agent.request"]
    assert "speech.answered" not in stages


def test_a_late_line_is_not_said_into_a_conversation(sim, make_brain):
    brain = make_brain()
    brain.start()
    said: List[str] = []
    brain._speak_with_mood = lambda text, **_kw: said.append(text)
    result, seen_at = {"name": "Ali", "label": "person"}, time.time()
    brain._compose_greeting_for_person = lambda *_a: "Selam Ali!"
    brain._run_scene = lambda *_a, **_k: False
    brain._greet_person("Ali", result, seen_at)
    assert said == ["Selam Ali!"]
    brain._greeted_at.clear()
    brain.state["last_speech_time"] = time.time()  # Ali started to talk while the line was on its way
    brain._greet_person("Ali", result, seen_at)
    brain._greet_person("Ali", result, seen_at - 60.0)  # and this one is a minute old
    assert said == ["Selam Ali!"]


def test_sleep_mode_is_followed_at_once(sim, make_brain):
    brain = make_brain()
    brain.start()
    sim.wait_for(lambda: False, 1.0)
    sim.responses["/state/get"] = {"operational": "sleep"}
    assert sim.wait_for(lambda: brain.state["is_sleeping"], 2.0)
