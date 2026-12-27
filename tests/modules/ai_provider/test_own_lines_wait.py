"""Greetings and small talk come over the chat route: nobody asked for them, so whoever did ask goes first."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.ai_provider.api.chat_routes import get_chat_router
from modules.ai_provider.services import clients
from modules.ai_provider.services.chat import OllamaChatService
from modules.autonomy.services.client import ServiceClient
from modules.common import model_queue
from modules.common.model_queue import PERSON, ModelQueue

_TRANSLATOR = SimpleNamespace(
    BRIDGE_LANG="en", cfg=SimpleNamespace(enabled=False, default_source_lang="tr"),
    normalize_lang=lambda v, fallback="tr": v or fallback, detect_language=lambda q: "tr",
    to_bridge=lambda q, s: q, from_bridge=lambda a, t: a,
)


@pytest.fixture
def ollama():
    """Writes "selam " until it is hung up, at most ``words`` times."""
    state = SimpleNamespace(words=3, asked=0, hung_up=threading.Event())

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            state.asked += 1
            self.send_response(200)
            self.end_headers()
            try:
                for left in range(state.words, 0, -1):
                    piece = {"message": {"content": "selam "}, "done": left == 1}
                    self.wfile.write(json.dumps(piece).encode() + b"\n")
                    self.wfile.flush()
                    time.sleep(0.01)
            except OSError:
                state.hung_up.set()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture
def robot(ollama, monkeypatch):
    queue = ModelQueue()
    monkeypatch.setattr(model_queue, "MODEL_QUEUE", queue)
    monkeypatch.setattr(clients, "MODEL_QUEUE", queue)
    service = OllamaChatService(clients.OllamaClient(base_url=ollama.url, model="m"), use_persona_as_model=False)
    app = FastAPI()
    app.include_router(get_chat_router(service, _TRANSLATOR, "m", "ollama", "sentry", "", 1.0, False), prefix="/ollama")
    web = TestClient(app)
    brain = ServiceClient.__new__(ServiceClient)
    brain.request_timeouts = {"ollama_line_s": 0.2}
    brain._post = lambda service, endpoint, body, params, timeout_s: web.post(f"/{service}{endpoint}", params=params).json()
    return SimpleNamespace(queue=queue, brain=brain, web=web)


def test_a_line_comes_when_nobody_asks(robot):
    assert robot.brain.chat_line("Selam ver", language="tr")["answer"].strip() == "selam selam selam"


def test_a_line_is_given_up_while_a_person_is_answered(robot, ollama):
    robot.queue.person_asks("turn")
    got = robot.brain.chat_line("Selam ver", language="tr")
    assert (got["ok"], got["reason"]) == (False, "model_busy"), "the ready-made line is taken"
    robot.queue.person_is_answered("turn")
    time.sleep(0.05)
    assert ollama.asked == 0, "nor is it asked later, when nobody waits for it any more"


def test_a_line_is_cut_off_and_hung_up_when_a_person_asks(robot, ollama):
    ollama.words = 2000
    got = []
    line = threading.Thread(target=lambda: got.append(robot.brain.chat_line("Selam ver", language="tr")), daemon=True)
    line.start()
    until = time.monotonic() + 3
    while not ollama.asked:
        assert time.monotonic() < until
        time.sleep(0.005)
    robot.queue.person_asks("turn")
    with robot.queue.acquire(PERSON, wait_s=1.0):
        pass
    line.join(3)
    assert got[0]["reason"] == "model_busy"
    assert ollama.hung_up.wait(3), "the computer stops writing"


def test_what_a_person_asks_over_the_route_is_answered_as_before(robot, ollama):
    ollama.words = 1  # asked for in one piece
    robot.queue.person_asks("another turn")
    assert robot.web.post("/ollama/chat", params={"query": "selam"}).json()["answer"].strip()
