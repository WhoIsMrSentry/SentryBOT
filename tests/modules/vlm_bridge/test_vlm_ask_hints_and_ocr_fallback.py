"""Questions about the picture and the writing in it."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

np = pytest.importorskip("numpy")

from modules.vlm_bridge.api.analysis import get_analysis_router  # noqa: E402
from modules.vlm_bridge.services.processor import VisionProcessor  # noqa: E402
from modules.vlm_bridge.services.vision_client import VisionClient  # noqa: E402

FRAME = np.full((48, 64, 3), 128, np.uint8)


class Model(VisionClient):
    model = "test"

    def __init__(self, answer):
        super().__init__()
        self.answer, self.asked = answer, []

    def _call_model(self, prompt, _picture, _tokens, _turn):
        self.asked.append(prompt)
        return self.answer


@pytest.fixture
def vision():
    proc = VisionProcessor({"vision": {"modes": {"ocr": True}}, "vision_llm": {"enabled": False}})
    proc.set_camera_hardware_available(True)
    proc._note_frame(FRAME)
    proc.latest_results = [
        {"label": "person", "name": "Emir", "confidence": 0.9},
        {"label": "person", "name": "Unknown"},
        {"label": "laptop"},
    ]
    return proc


def _post(vision, path, body):
    app = FastAPI()
    app.include_router(get_analysis_router(vision, "http://127.0.0.1:8080"))
    return TestClient(app).post(path, json=body).json()


def test_a_question_is_answered_from_the_list_of_things_and_the_faces(vision):
    seen = {"held": "fincan, kahverengi", "things": [{"name": "lamba", "side": "left", "where": "masada"}]}
    vision.vlm_client = Model(json.dumps(seen))
    answer = _post(vision, "/ask", {"question": "Kameradaki kişi kim?"})
    assert answer["ok"] and "Emir" in answer["answer"] and "Unknown" not in answer["answer"]
    assert "fincan" in answer["text"] and "lamba (masada)" in answer["text"]
    [prompt] = vision.vlm_client.asked
    assert "Kameradaki kişi kim?" in prompt and "Emir" not in prompt  # the camera model is not told names


def test_the_model_reads_the_writing(vision):
    vision.vlm_client = Model("Süt\n\nEkmek")
    assert _post(vision, "/ocr", {}) == {"ok": True, "text": "Süt\n\nEkmek", "lines": ["Süt", "Ekmek"], "source": "vlm"}


@pytest.mark.parametrize("answer", ["", "YOK", "yok."])
def test_no_writing_is_no_error(vision, answer):
    vision.vlm_client = Model(answer)
    assert _post(vision, "/ocr", {}) == {"ok": True, "text": "", "lines": [], "source": "vlm"}


def test_without_a_picture_it_says_so(vision):
    vision._frame_at = float("-inf")
    vision._capture_thread = SimpleNamespace(is_alive=lambda: True)
    assert _post(vision, "/ocr", {})["error"] == "no_frame_available"
    answer = _post(vision, "/ask", {"question": "Ne var?"})
    assert (answer["ok"], answer["reason"]) == (False, "no_picture") and "Kamera kapalı" in answer["answer"]
