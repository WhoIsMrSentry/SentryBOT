"""The language model is loaded at the start, also when its computer is switched on after the robot."""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
import requests

from modules.agent_core.services import model_warm_up
from modules.agent_core.services.agent import AgentOrchestrator
from modules.agent_core.services.model_warm_up import ModelWarmUp

ASKED = {"model": "sentry", "messages": []}


class Computer:
    """Answers the requests one after another as ``answers`` says; an exception means that it is not there."""

    def __init__(self, monkeypatch, *answers):
        self.answers, self.asked, self.limits = list(answers), [], []
        monkeypatch.setattr(model_warm_up.requests, "post", self.post)

    def post(self, url, json, timeout, **_kwargs):
        self.asked.append((url, json))
        self.limits.append(timeout)
        answer = self.answers.pop(0)
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(status_code=answer, text="what it says")


def warm_up(read, **cfg):
    made = ModelWarmUp({"retry_s": 0.01, **cfg}, "http://pc:11434", lambda: ASKED, lambda: read.append("prompt"))
    made.start()
    return made


def test_it_waits_for_a_computer_that_is_switched_on_later(monkeypatch, caplog):
    computer, read = Computer(monkeypatch, requests.ConnectionError(), requests.ConnectTimeout(), 200), []
    with caplog.at_level("INFO", logger="agent.warm_up"):
        warm_up(read)._thread.join(5)
    assert computer.asked == [("http://pc:11434/api/chat", ASKED)] * 3 and read == ["prompt"]
    assert computer.limits[0][1] >= 60  # a cold load took 23 s; the limit of an answer (30 s) was almost too short
    assert caplog.text.count("not there yet") == 1 and "is ready" in caplog.text


def test_it_runs_until_the_model_is_there(monkeypatch):
    loaded = threading.Event()
    Computer(monkeypatch, lambda: 200 if loaded.wait(5) else 500)
    warming = warm_up([])
    assert warming.running
    loaded.set()
    warming._thread.join(5)
    assert not warming.running


def test_a_no_is_told_and_not_asked_again(monkeypatch, caplog):
    computer, read = Computer(monkeypatch, 404), []
    warm_up(read)._thread.join(5)
    assert len(computer.asked) == 1 and not read and "HTTP 404" in caplog.text


def test_it_ends_with_the_robot_and_can_be_switched_off(monkeypatch):
    computer = Computer(monkeypatch, *[requests.ConnectionError()] * 3)
    warming = warm_up([], retry_s=30)
    warming.stop()
    warming._thread.join(5)
    assert not warming.running
    before = len(computer.asked)
    assert not warm_up([], enabled=False).running and len(computer.asked) == before


@pytest.mark.parametrize(("busy", "reads"), [(False, 1), (True, 0)])
def test_reading_ahead_does_not_go_before_somebody_who_waits(busy, reads):
    asked = []
    agent = SimpleNamespace(
        is_busy=busy, num_ctx=8192, temperature=0.1, _chat_turn=lambda *a: asked.append(a), _get_active_persona_model=lambda: "sentry",
        _stable_system_prompt=lambda lang: "you are", tool_picker=SimpleNamespace(pick=lambda _w, tools: tools),
        tool_registry=SimpleNamespace(get_tool_schema=lambda: []),
    )
    AgentOrchestrator._read_prompt_ahead(agent)
    assert len(asked) == reads and agent._ollama_probe_ok_until > 0


def test_loading_uses_the_context_size_of_the_answers():
    """Another size would make Ollama load the model a second time."""
    agent = SimpleNamespace(num_ctx=8192, ollama_keep_alive=-1, _pick_runtime_model=str.lower, _get_active_persona_model=lambda: "SENTRY")
    assert AgentOrchestrator._loading_request(agent) == {"model": "sentry", "messages": [], "keep_alive": -1, "options": {"num_ctx": 8192}}
