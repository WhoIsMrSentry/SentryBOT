"""What the robot sees is told also when the model on the PC does not answer."""
from __future__ import annotations

import time

import pytest

np = pytest.importorskip("numpy")

from modules.vlm_bridge.services.processor import VisionProcessor  # noqa: E402

FRAME = np.zeros((48, 64, 3), np.uint8)


class Model:
    model = "test"

    def __init__(self, answer):
        self.answer = answer

    def analyze_frame(self, _frame, **_how):
        return self.answer


@pytest.fixture
def vision():
    proc = VisionProcessor({"vision_llm": {"enabled": False}})
    proc._note_frame(FRAME)
    proc.latest_results = [{"label": "person", "name": "Unknown", "confidence": 0.9, "bbox": [1, 1, 10, 10]}]
    return proc


def test_a_silent_model_leaves_what_the_camera_knows(vision):
    vision.vlm_client = Model(None)
    context = vision.refresh_visual_context()
    assert len(context["people"]) == 1 and context["summary"] == ""
    assert context["described_ago_s"] is None and "Tanınmayan biri" in context["text"]


def test_the_words_of_the_model_are_told_with_their_age_and_people_come_from_the_list(vision):
    vision.vlm_client = Model({"summary": "Masada bir bardak var.", "objects": ["bardak"], "hazards": [{"label": "ateş"}]})
    assert vision.refresh_visual_context()["summary"] == "Masada bir bardak var."
    vision.latest_results = []  # the person has left since
    vision.visual_context_cache._last_update = time.time() - 120
    context = vision.get_latest_visual_context()
    assert context["people"] == [] and context["hazards"] == []  # a hazard two minutes ago is not one now
    assert "Masada bir bardak var." in context["text"] and "2 dakika önce" in context["text"]
