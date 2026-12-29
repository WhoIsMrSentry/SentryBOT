"""When the PC does not answer, the remote server looks at the picture."""
from __future__ import annotations

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from modules.common import remote_server  # noqa: E402
from modules.vlm_bridge.services import ollama_vlm_client  # noqa: E402
from modules.vlm_bridge.services.model_gate import Dropped  # noqa: E402

PC, SERVER = "http://pc.local:11434", "https://robot.example.com"
FRAME = np.zeros((48, 64, 3), np.uint8)


class Line:
    asked: list = []
    pc_says: object = "from the pc"

    def __init__(self, url, _timeout, headers=None):
        self.url, self.headers = url, headers

    def hang_up(self):
        pass

    def post(self, question):
        self.asked.append((self.url, question["model"], self.headers))
        said = Line.pc_says if self.url.startswith(PC) else "from the server"
        if isinstance(said, Exception):
            raise said
        return {"message": {"content": said}}


@pytest.fixture
def client(monkeypatch):
    Line.asked, Line.pc_says = [], "from the pc"
    monkeypatch.setattr(ollama_vlm_client, "DroppableRequest", Line)
    monkeypatch.setattr(remote_server, "_keys", {SERVER: "secret"})
    second = {"base_url": SERVER, "model": "big", "pc_rests_s": 60}
    return ollama_vlm_client.OllamaVLMClient({"base_url": PC, "model": "small", "second": second})


def test_the_pc_goes_first_and_never_sees_the_key(client):
    assert client.extract_text_ocr(FRAME) == "from the pc"
    assert Line.asked == [(f"{PC}/api/chat", "small", None)]


def test_the_server_stands_in_and_the_pc_is_left_alone_for_a_while(client):
    Line.pc_says = ConnectionError("away")
    assert [client.extract_text_ocr(FRAME) for _ in range(2)] == ["from the server"] * 2
    there = (f"{SERVER}/api/chat", "big", {"Authorization": "Bearer secret"})
    assert Line.asked == [(f"{PC}/api/chat", "small", None), there, there]
    client._ask_pc_from, Line.pc_says = float("-inf"), "from the pc"
    assert client.extract_text_ocr(FRAME) == "from the pc"


def test_a_look_that_was_dropped_is_not_taken_again_elsewhere(client):
    Line.pc_says = Dropped()
    assert client.analyze_frame(FRAME) is None and len(Line.asked) == 1


def test_without_a_server_the_error_stays_an_error(monkeypatch, client):
    alone, Line.pc_says = ollama_vlm_client.OllamaVLMClient({"base_url": PC, "model": "small"}), ConnectionError("away")
    assert alone.extract_text_ocr(FRAME) is None and len(Line.asked) == 1
