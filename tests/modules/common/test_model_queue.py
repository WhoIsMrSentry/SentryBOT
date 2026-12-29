"""A person's question goes before the robot's own thoughts, from the first word until the answer is written."""
from __future__ import annotations

import threading
import time

import pytest

from modules.agent_core.services.agent_context import _PriorityOllamaAdapter
from modules.common import model_queue
from modules.common.abortable import Abandoned, iterate
from modules.common.model_queue import PERSON, ModelBusy, ModelQueue, ask_for_itself


@pytest.fixture
def line(monkeypatch):
    fresh = ModelQueue()
    monkeypatch.setattr(model_queue, "MODEL_QUEUE", fresh)
    monkeypatch.setattr("modules.agent_core.services.agent_context.MODEL_QUEUE", fresh)
    return fresh


class Ollama:
    """Like the package: a streamed request is sent when its first piece is read."""

    def __init__(self, pause_s=0.0):
        self.log, self.pause_s = [], pause_s
        self.silent = threading.Event()  # set: the computer was switched off
        self.over = threading.Event()

    def chat(self, model="m", messages=(), stream=False):
        words = messages[0]["content"].split()
        return self._write(words) if stream else {"message": {"content": " ".join(self._words(words))}}

    def _words(self, words):
        return [piece["message"]["content"] for piece in self._write(words)]

    def _write(self, words):
        self.log.append(f"+{words[0]}")
        try:
            for word in words:
                if self.silent.is_set():
                    self.over.wait(5)
                time.sleep(self.pause_s)
                yield {"message": {"content": word + " "}}
        finally:
            self.log.append(f"-{words[0]}")


def _asks(text):
    return {"messages": [{"role": "user", "content": text}]}


def _in_background(do):
    got = []

    def run():
        try:
            got.append(do())
        except Exception as exc:
            got.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, got


def _until(true, limit_s=2.0):
    until = time.monotonic() + limit_s
    while not true():
        assert time.monotonic() < until, "it never happened"
        time.sleep(0.005)


def test_a_streamed_answer_keeps_its_place_until_the_last_word(line):
    """2026-12-29: it gave up its place before its request was sent, and a waiting greeting went first."""
    ollama = Ollama(pause_s=0.02)
    client = _PriorityOllamaAdapter(ollama)
    answer = client.chat(stream=True, priority=PERSON, **_asks("answer one two"))
    greeting, _ = _in_background(lambda: client.chat(priority=1, **_asks("greeting")))
    time.sleep(0.05)
    assert ollama.log == [], "the greeting waits, although nothing of the answer was read yet"
    assert len(list(answer)) == 3
    greeting.join(2)
    assert ollama.log == ["+answer", "-answer", "+greeting", "-greeting"]


@pytest.mark.parametrize("end", ["error", "enough", "closed unread"])
def test_the_place_is_free_however_the_answer_ends(line, end):
    ollama = Ollama()
    client = _PriorityOllamaAdapter(ollama)
    if end == "error":
        ollama._write = lambda words: (_ for _ in ()).throw(ConnectionError("gone"))
        with pytest.raises(ConnectionError):
            list(client.chat(stream=True, **_asks("answer")))
    elif end == "enough":
        for _ in iterate(lambda: client.chat(stream=True, **_asks("answer one two")), lambda: False):
            break
    else:
        client.chat(stream=True, **_asks("answer")).close()
    with line.acquire(PERSON, wait_s=1.0):
        pass


def test_a_new_question_does_not_wait_for_an_interrupted_silent_answer(line):
    ollama = Ollama()
    ollama.silent.set()
    client = _PriorityOllamaAdapter(ollama)
    stop = threading.Event()
    old, got = _in_background(lambda: list(iterate(lambda: client.chat(stream=True, **_asks("old")), stop.is_set)))
    _until(lambda: ollama.log == ["+old"])
    stop.set()
    with line.acquire(PERSON, wait_s=1.0):
        pass
    old.join(2)
    assert isinstance(got[0], Abandoned)
    ollama.over.set()


def test_a_question_interrupted_while_it_waits_is_never_asked(line):
    ollama = Ollama()
    client = _PriorityOllamaAdapter(ollama)
    stop = threading.Event()
    with line.acquire(1):
        old, got = _in_background(lambda: list(iterate(lambda: client.chat(stream=True, **_asks("old")), stop.is_set)))
        _until(lambda: line._queue)
        stop.set()
        old.join(2)
        assert isinstance(got[0], Abandoned) and not line._queue
    time.sleep(0.05)
    assert ollama.log == []


def test_nothing_of_its_own_between_the_steps_of_a_turn(line):
    """While the camera looks or a tool works, nobody holds the queue."""
    line.person_asks("turn")
    order = []
    own, _ = _in_background(lambda: ask_for_itself(Ollama(), **_asks("thought")) and order.append("thought"))
    for step in ("first step", "second step"):
        with line.acquire(PERSON):
            order.append(step)
        time.sleep(0.03)
    line.person_is_answered("turn")
    own.join(2)
    assert order == ["first step", "second step", "thought"]


def test_an_own_request_gives_up_instead_of_waiting_for_ever(line):
    line.own_wait_s = 0.05
    line.person_asks("turn")
    ollama = Ollama()
    with pytest.raises(ModelBusy):
        ask_for_itself(ollama, **_asks("thought"))
    assert ollama.log == [] and not line._queue


@pytest.mark.parametrize("silent", [False, True])
def test_a_person_cuts_off_what_the_robot_asks_for_itself(line, silent):
    ollama = Ollama(pause_s=0.01)
    if silent:
        ollama.silent.set()
    own, got = _in_background(lambda: ask_for_itself(ollama, **_asks("thought " * 200)))
    _until(lambda: ollama.log)
    line.person_asks("turn")
    asked_at = time.monotonic()
    with line.acquire(PERSON, wait_s=1.0):
        assert time.monotonic() - asked_at < 0.3
    own.join(2)
    assert isinstance(got[0], ModelBusy)
    ollama.over.set()
    _until(lambda: ollama.log == ["+thought", "-thought"])  # hung up


def test_a_switched_off_computer_does_not_hold_the_queue(line):
    line.own_silence_s = 0.1
    ollama = Ollama()
    ollama.silent.set()
    with pytest.raises(ConnectionError):
        ask_for_itself(ollama, **_asks("thought"))
    with line.acquire(PERSON, wait_s=1.0):
        pass
    ollama.over.set()


def test_an_own_answer_is_whole_and_does_not_line_up_twice(line):
    class WithTools(Ollama):
        def _write(self, words):
            yield {"message": {"content": "a"}}
            yield {"message": {"content": "b", "tool_calls": [{"function": {"name": "look"}}]}}

    for client in (WithTools(), _PriorityOllamaAdapter(WithTools())):
        answer = ask_for_itself(client, **_asks("plan"))["message"]
        assert answer["content"] == "ab" and answer["tool_calls"][0]["function"]["name"] == "look"


def test_a_package_that_cannot_stream_is_asked_plainly(line):
    class Old:
        def chat(self, model, messages):
            return {"message": {"content": "tamam"}}

    assert ask_for_itself(Old(), model="m", messages=[])["message"]["content"] == "tamam"

