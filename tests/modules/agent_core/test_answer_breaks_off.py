"""The computer of the model goes away in the middle of an answer: no second attempt, no silence."""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from modules.common.abortable import Abandoned, iterate
from modules.agent_core.services.agent import AgentOrchestrator
from modules.agent_core.services.agent_streaming import AgentStreamingMixin


def _silent_after(*items):
    """Words, and then nothing more, like a computer that was switched off."""
    yield from items
    threading.Event().wait(5)


def test_silence_is_noticed_and_the_server_is_asked():
    asked, heard, t0 = [], [], time.monotonic()
    with pytest.raises(ConnectionError):
        for word in iterate(lambda: _silent_after("a", "b"), quiet_s=0.1, still_there=lambda: bool(asked.append(1))):
            heard.append(word)
    assert heard == ["a", "b"] and asked == [1, 1], "one late answer is no proof"
    assert time.monotonic() - t0 < 2.0


def _says_no_after(seconds, asked=None):
    def still_there():
        if asked is not None:
            asked.append(time.monotonic())
        time.sleep(seconds)
        return False

    return still_there


def _answer_after(seconds):
    time.sleep(seconds)
    yield "Sen Emir'sin."


def test_an_answer_that_comes_while_the_server_is_asked_is_not_thrown_away():
    """2026-12-28: finished after 1.62 s, but asked at 1.5 s and given up at 2.5 s, "I cannot reach my computer"."""
    t0 = time.monotonic()
    got = list(iterate(lambda: _answer_after(0.3), quiet_s=0.15, still_there=_says_no_after(0.4), checks=1))
    assert got == ["Sen Emir'sin."]
    assert time.monotonic() - t0 < 0.5, "nor does it wait for the question to end"


def test_one_late_yes_is_not_the_end():
    answers = iter([False, True, False, True])
    got = list(iterate(lambda: _answer_after(0.6), quiet_s=0.1, still_there=lambda: next(answers, True)))
    assert got == ["Sen Emir'sin."]


def test_an_old_no_does_not_count_for_the_next_silence():
    def words():
        for word in "abcd":
            time.sleep(0.2)
            yield word

    asked = []
    got = list(iterate(words, quiet_s=0.1, still_there=_says_no_after(0.12, asked)))
    assert got == list("abcd") and len(asked) >= 3, "once in every silence, never twice in a row"


def test_a_check_that_fails_is_a_no():
    def broken():
        raise RuntimeError("no network")

    with pytest.raises(ConnectionError):
        list(iterate(lambda: _silent_after(), quiet_s=0.05, still_there=broken))


def test_a_new_question_does_not_wait_for_the_check():
    stop = threading.Event()
    threading.Timer(0.25, stop.set).start()
    t0 = time.monotonic()
    with pytest.raises(Abandoned):
        list(iterate(lambda: _silent_after(), stop.is_set, quiet_s=0.1, still_there=_says_no_after(1.0)))
    assert time.monotonic() - t0 < 0.6


@pytest.fixture
def busy_ollama():
    """It lists its models only after a while, as it does while it writes an answer."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            if self.path == "/api/tags":
                time.sleep(1.3)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", asked
    server.shutdown()
    server.server_close()


def test_the_check_is_a_light_question(busy_ollama):
    url, asked = busy_ollama
    agent = SimpleNamespace(ollama_client=object(), ollama_base_url=url, _is_real_ollama_client=lambda _client: True)
    assert AgentOrchestrator._ollama_answers(agent) is True
    assert asked == ["/api/version"]
    agent.ollama_base_url = "http://127.0.0.1:9"  # nobody is there
    assert AgentOrchestrator._ollama_answers(agent) is False


def test_a_slow_model_is_waited_for():
    def slow():
        yield 1
        time.sleep(0.35)
        yield 2

    asked = []
    assert list(iterate(slow, quiet_s=0.1, still_there=lambda: not asked.append(1))) == [1, 2]
    assert asked, "it was asked, it answered, so the robot kept waiting"


def test_the_number_of_checks_is_the_setting(monkeypatch):
    from modules.agent_core.services import agent_streaming

    seen = {}
    monkeypatch.setattr(agent_streaming, "iterate", lambda _make, _cancelled, **how: seen.update(how) or iter(()))
    agent = _Streaming(None)
    agent.stream_quiet_s, agent.stream_checks = 1.5, 3
    agent._chat_maybe_stream("m", [], None, None, on_sentence=lambda *_a: None)
    assert (seen["quiet_s"], seen["checks"]) == (1.5, 3)


class _Streaming(AgentStreamingMixin):
    llm_provider = "ollama"
    persona_stream_enabled = True

    def __init__(self, error):
        self.error, self.second_calls, self.ollama_client = error, 0, self

    def chat(self, **_kwargs):
        yield {"message": {"content": "Merhaba dostum. "}}
        raise self.error

    def _pick_runtime_model(self, model):
        return model

    def _chat_turn(self, *_args, **_kwargs):
        self.second_calls += 1
        return {"message": {"content": "tam cevap"}}

    _is_provider_transport_error = staticmethod(AgentOrchestrator._is_provider_transport_error)


def test_a_lost_connection_is_not_tried_again():
    agent = _Streaming(ConnectionError("gone"))
    with pytest.raises(ConnectionError):
        agent._chat_maybe_stream("m", [], None, None, on_sentence=lambda *_a: None)
    assert agent.second_calls == 0


def test_another_error_still_gets_the_plain_answer():
    agent = _Streaming(ValueError("strange chunk"))
    out = agent._chat_maybe_stream("m", [], None, None, on_sentence=lambda *_a: None)
    assert out["message"]["content"] == "tam cevap"


@pytest.mark.parametrize(
    "sentences, languages",
    [
        (["Merhaba!", "How are you doing today my friend?", "I am very happy to see you."], ["tr", "en", "en"]),
        (["Bugün hava çok güzel.", "Okay.", "Dışarı çıkalım mı?"], ["tr", "tr", "tr"]),
        (["Hello my friend, how are you?", "Merhaba, bugün nasılsın?"], ["en", "tr"]),
    ],
)
def test_every_sentence_gets_the_voice_of_its_language(sentences, languages):
    now, got = "tr", []
    for index, sentence in enumerate(sentences):
        now = AgentOrchestrator._sentence_language(sentence, index, now)
        got.append(now)
    assert got == languages
