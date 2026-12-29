"""One program, one address, one key: who may come in, and what is behind the door."""
from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi import APIRouter
from fastapi.testclient import TestClient
import pytest
import uvicorn

from services.remote_server import settings as server_settings
from services.remote_server.app import create_app

KEY = "k" * 32
MINE = {"Authorization": f"Bearer {KEY}"}


def settings(**changed):
    return {**server_settings.load({}), "token": KEY, **changed}


class Echo:
    """A part that says back what it hears."""

    def __init__(self):
        self.router = APIRouter()
        self.router.add_api_route("/echo", self.echo, methods=["POST"])

    def echo(self, body: dict) -> dict:
        return body

    def health(self) -> dict:
        return {"ready": True}

    async def close(self) -> None:
        pass


def client(**changed) -> TestClient:
    return TestClient(create_app(settings(**changed), parts={"echo": Echo()}))


# -- settings ------------------------------------------------------------------------------
def test_every_value_can_come_from_the_environment():
    found = server_settings.load({
        "SENTRYBOT_SERVER_PORT": "9000",
        "SENTRYBOT_SERVER_BRAIN_ENABLED": "false",
        "SENTRYBOT_SERVER_PICTURES_COMFY_URL": "http://comfy:8188",
        "SENTRYBOT_SERVER_PICTURES_COMFY_TIMEOUT_S": "20",
    })
    assert found["port"] == 9000 and found["brain"]["enabled"] is False
    assert found["pictures"]["comfy_url"] == "http://comfy:8188" and found["pictures"]["comfy_timeout_s"] == 20.0


@pytest.mark.parametrize("name, text", [("PORT", "abc"), ("BRAIN_ENABLED", "3"), ("REQUESTS_PER_MINUTE", "true")])
def test_a_wrong_value_is_told_and_not_guessed(name, text):
    with pytest.raises(ValueError, match=f"SENTRYBOT_SERVER_{name}"):
        server_settings.load({f"SENTRYBOT_SERVER_{name}": text})


@pytest.mark.parametrize("host, key, may_start", [
    ("127.0.0.1", "", True), ("localhost", "", True), ("::1", "", True),
    ("0.0.0.0", "", False), ("0.0.0.0", "short", False), ("192.168.1.5", "", False), ("0.0.0.0", KEY, True),
])
def test_it_does_not_start_open_to_the_house_without_a_key(host, key, may_start):
    assert (server_settings.why_unsafe({"host": host, "token": key}) == "") is may_start


def test_an_example_key_is_no_key():
    assert server_settings.load({"SENTRYBOT_SERVER_TOKEN": "changeme"})["token"] == ""


# -- the door --------------------------------------------------------------------------------
@pytest.mark.parametrize("headers, status", [
    ({}, 401), ({"Authorization": "Bearer wrong"}, 401), ({"Authorization": KEY}, 401), ({"X-Auth-Token": "ş"}, 401),
    (MINE, 200), ({"X-Auth-Token": KEY}, 200),
])
def test_only_the_key_opens(headers, status):
    encoded = {name: value.encode("utf-8") for name, value in headers.items()}
    assert client().post("/echo", json={"a": 1}, headers=encoded).status_code == status


def test_without_the_key_it_says_only_that_it_is_there():
    door = client()
    assert door.get("/healthz").json() == {"ok": True}
    for path in ("/status", "/docs", "/openapi.json", "/api/tags", "/tts/voices/piper", "/image/jobs"):
        assert door.get(path).status_code == 401, path
    assert door.get("/status", headers=MINE).json() == {"ok": True, "parts": {"echo": {"ready": True}}}


def test_too_many_requests_wait():
    door = client(requests_per_minute=3)
    assert [door.get("/healthz").status_code for _ in range(5)] == [200, 200, 200, 429, 429]


def test_too_much_is_refused_also_when_the_size_is_not_told():
    door = client(max_body_mb=0.001)
    assert door.post("/echo", json={"a": "x" * 5000}, headers=MINE).status_code == 413
    parts = (b'{"a": "', b"x" * 5000, b'"}')
    told_nothing = door.post("/echo", content=iter(parts), headers={**MINE, "Content-Type": "application/json"})
    assert told_nothing.status_code == 413


# -- the brain ---------------------------------------------------------------------------------
class SlowOllama(BaseHTTPRequestHandler):
    """Writes a word every 50 ms until nobody listens."""

    protocol_version = "HTTP/1.1"
    asked: list = []
    left_alone = threading.Event()

    def do_GET(self):
        self._answer(json.dumps({"models": [{"name": "sentry:latest"}]}).encode())

    def do_POST(self):
        question = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).asked.append((self.path, question, dict(self.headers)))
        if not question.get("stream"):
            return self._think()
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            for number in range(question["words"]):
                line = json.dumps({"message": {"content": f"{number} "}}).encode() + b"\n"
                self.wfile.write(b"%x\r\n%s\r\n" % (len(line), line))
                time.sleep(0.05)
            self.wfile.write(b"0\r\n\r\n")
        except OSError:
            type(self).left_alone.set()

    def _think(self):
        """Like Ollama: nothing is written until the whole answer is there, but it notices when nobody waits."""
        self.connection.settimeout(5)
        try:
            if self.connection.recv(1) == b"":
                type(self).left_alone.set()
        except TimeoutError:
            self._answer(b'{"message": {"content": "too late"}}')

    def _answer(self, body: bytes):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


@pytest.fixture
def server():
    """The real program on a real port, before an Ollama that takes its time."""
    SlowOllama.asked, SlowOllama.left_alone = [], threading.Event()
    ollama = ThreadingHTTPServer(("127.0.0.1", 0), SlowOllama)
    ollama.daemon_threads = True
    threading.Thread(target=ollama.serve_forever, daemon=True).start()
    from services.remote_server.brain import Brain

    config = settings(ollama_url=f"http://127.0.0.1:{ollama.server_port}")
    door = socket.create_server(("127.0.0.1", 0))
    runner = uvicorn.Server(uvicorn.Config(create_app(config, parts={"brain": Brain(config)}), log_level="error"))
    running = threading.Thread(target=runner.run, kwargs={"sockets": [door]}, daemon=True)
    running.start()
    deadline = time.monotonic() + 10
    while not runner.started and time.monotonic() < deadline:
        time.sleep(0.02)
    yield door.getsockname()[1]
    runner.should_exit = True
    running.join(5)
    ollama.shutdown()


def ask(port: int, path: str, question: dict) -> http.client.HTTPConnection:
    line = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    line.request("POST", path, json.dumps(question), {**MINE, "Content-Type": "application/json"})
    return line


def test_words_come_one_by_one_and_the_key_stays_at_the_door(server):
    started = time.monotonic()
    answer = ask(server, "/api/chat", {"stream": True, "words": 20}).getresponse()
    first = answer.readline()
    assert json.loads(first)["message"]["content"] == "0 " and time.monotonic() - started < 0.8
    assert len(answer.read().splitlines()) == 19
    [(path, question, headers)] = SlowOllama.asked
    assert path == "/api/chat" and question == {"stream": True, "words": 20}
    assert KEY not in str(headers)


def test_ollama_stops_when_the_robot_hangs_up_in_the_middle(server):
    line = ask(server, "/api/chat", {"stream": True, "words": 200})
    line.getresponse().readline()
    line.sock.shutdown(socket.SHUT_RDWR)
    line.close()
    assert SlowOllama.left_alone.wait(3)


def test_ollama_stops_when_the_robot_hangs_up_before_the_answer(server):
    line = ask(server, "/api/chat", {"stream": False})
    time.sleep(0.3)
    line.sock.shutdown(socket.SHUT_RDWR)
    line.close()
    assert SlowOllama.left_alone.wait(3)


@pytest.mark.parametrize("method, act", [("POST", "pull"), ("POST", "create"), ("POST", "delete"), ("DELETE", "delete"),
                                         ("POST", "copy"), ("POST", "push"), ("GET", "blobs"), ("POST", "tags")])
def test_models_cannot_be_changed_from_outside(server, method, act):
    line = http.client.HTTPConnection("127.0.0.1", server, timeout=5)
    line.request(method, f"/api/{act}", "{}", MINE)
    assert line.getresponse().status in (404, 405) and SlowOllama.asked == []


def test_it_tells_which_models_are_there(server):
    line = http.client.HTTPConnection("127.0.0.1", server, timeout=5)
    line.request("GET", "/status", headers=MINE)
    assert json.loads(line.getresponse().read())["parts"]["brain"] == {"ready": True, "models": ["sentry:latest"]}


def test_no_ollama_is_told_and_no_crash():
    from services.remote_server.brain import Brain

    config = settings(ollama_url="http://127.0.0.1:9")
    with TestClient(create_app(config, parts={"brain": Brain(config)})) as door:
        assert door.post("/api/chat", json={}, headers=MINE).status_code == 502
        assert door.get("/api/tags", headers=MINE).status_code == 502
        assert door.get("/status", headers=MINE).json()["ok"] is False
