"""The camera model answers one request at a time: a person goes first, a look the robot takes for itself gives way."""
from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from modules.vlm_bridge.services.model_gate import NEW_PERSON, QUESTION, SCENE, STOCK, ModelGate  # noqa: E402
from modules.vlm_bridge.services.ollama_vlm_client import OllamaVLMClient  # noqa: E402

FRAME = np.zeros((48, 64, 3), np.uint8)
NO_WAIT = {"least_between_s": 0.0, "look_again_s": 0.0, "quiet_after_talk_s": 0.2, "wait_for_model_s": 2.0}


@pytest.fixture
def pc():
    """A PC that needs ``delay`` seconds for an answer."""

    class _Slow(BaseHTTPRequestHandler):
        delay, asked = 0.0, threading.Event()

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            _Slow.asked.set()
            time.sleep(_Slow.delay)
            body = b'{"message": {"content": "Bir masa"}}'
            try:
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _Slow.url = f"http://127.0.0.1:{server.server_address[1]}"
    yield _Slow
    server.shutdown()


def _client(pc, **cfg):
    return OllamaVLMClient({"base_url": pc.url, "timeout_s": 5}, ModelGate({**NO_WAIT, **cfg}))


def _look(client, pc, delay):
    """The robot looks for itself, in the background, and the PC takes long."""
    pc.delay = delay
    pc.asked.clear()
    answers = []
    thread = threading.Thread(target=lambda: answers.append(client.analyze_frame(FRAME, reason=SCENE)), daemon=True)
    thread.start()
    assert pc.asked.wait(2)
    return thread, answers


def test_a_look_ends_at_once_when_somebody_talks(pc):
    client = _client(pc)
    thread, answers = _look(client, pc, delay=3)
    started = time.monotonic()
    client.gate.somebody_talks()
    thread.join(1)
    assert time.monotonic() - started < 0.5 and answers == [None]
    assert not client.gate.may_look(NEW_PERSON)  # quiet while the answer is written
    time.sleep(0.25)
    assert client.gate.may_look(SCENE)  # the dropped look has not used up the pause
    assert client.gate.status()["failures"] == 0


def test_a_question_does_not_wait_for_a_look_of_the_robot(pc):
    client = _client(pc)
    thread, answers = _look(client, pc, delay=3)
    pc.delay = 0.0
    started = time.monotonic()
    assert client.extract_text_ocr(FRAME) == "Bir masa"
    assert time.monotonic() - started < 1
    thread.join(1)
    assert answers == [None]


def test_two_questions_wait_for_each_other(pc):
    client = _client(pc)
    pc.delay = 0.2
    answers = []
    threads = [
        threading.Thread(target=lambda: answers.append(client.extract_text_ocr(FRAME))) for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(3)
    assert answers == ["Bir masa"] * 2


def test_the_robot_looks_for_itself_only_now_and_then():
    gate = ModelGate({"least_between_s": 0.1, "look_again_s": 60})
    with gate.turn(NEW_PERSON) as turn:
        turn.answered = True
        assert not gate.may_look(NEW_PERSON)
    assert not gate.may_look(NEW_PERSON)
    time.sleep(0.12)
    assert gate.may_look(NEW_PERSON) and not gate.may_look(SCENE) and not gate.may_look(STOCK)
    with gate.turn(SCENE) as turn:
        assert turn is None
    with gate.turn(QUESTION) as turn:
        assert turn is not None


def test_it_does_not_look_while_somebody_needs_the_robot():
    gate = ModelGate(NO_WAIT)
    gate.nobody_needs_it = lambda: False
    assert not gate.may_look(SCENE)
    with gate.turn(QUESTION) as turn:
        assert turn is not None


def test_a_silent_pc_is_asked_less_and_less():
    gate = ModelGate({"least_between_s": 0.02, "look_again_s": 0.0, "pause_max_s": 0.3})
    for _ in range(3):
        while not gate.may_look(SCENE):
            time.sleep(0.005)
        with gate.turn(SCENE):
            pass  # no answer
    time.sleep(0.1)
    assert not gate.may_look(SCENE)
    time.sleep(0.1)
    assert gate.may_look(SCENE)
