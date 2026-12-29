"""One text says what the robot sees: who, where, how, which things, and how old the description of the room is."""
from __future__ import annotations

import pytest

from modules.vlm_bridge.services import vision_prompts
from modules.vlm_bridge.services.scene_text import SceneWatch, scene_text
from modules.vlm_bridge.services.vision_client import VisionClient

EMIR = {
    "label": "person", "name": "Emir", "confidence": 0.9, "relationship": "owner", "distance_m": 1.2, "side": "left",
    "emotion": "joy", "age_range": "20-30", "clothes": "mavi gömlek",
}


def test_a_person_in_one_sentence():
    text = scene_text([EMIR])
    for part in ("Emir", "robotun sahibi", "solda", "20-30"):
        assert part in text
    assert "Unknown" not in text and "joy" not in text  # the chat model reads Turkish


def test_nobody_there_is_said_only_when_it_looks():
    assert "kimse" in scene_text([])
    assert "kimse" not in scene_text([EMIR])


def test_a_stranger_has_no_name():
    text = scene_text([{"label": "person", "name": "Unknown", "distance_m": 2.0}])
    assert "Tanınmayan biri" in text and "Unknown" not in text


def test_doubt_about_a_face_is_told():
    assert "emin değil" in scene_text([{**EMIR, "confidence": 0.52}]) and "emin değil" not in scene_text([EMIR])


def test_things_have_turkish_names():
    text = scene_text([], ["laptop", "cup"])
    assert "dizüstü bilgisayar" in text and "laptop" not in text


def test_what_was_described_earlier_is_told_as_the_past():
    text = scene_text([], ["cup"], "Masada bir lamba var.", 25.0, ["lamba"])
    now, then = text.split("25 saniye önce sahne şöyleydi:")
    assert "bardak" in now and "lamba" not in now and "O sırada görünen eşyalar: lamba." in then
    assert "Az önce sahne şöyleydi" in scene_text([], [], "Masada bir lamba var.", 0.4)


def test_things_somebody_saw_after_the_description_have_their_own_age():
    text = scene_text([], [], "Bir oda.", 300.0, ["fincan"], 40.0)
    assert "5 dakika önce sahne şöyleydi: Bir oda." in text and "40 saniye önce görünen eşyalar: fincan." in text
    assert "fincan" in scene_text([], things_then=["fincan"], things_ago_s=2.0)  # also without any description


class _Model(VisionClient):
    answer = ""

    def _call_model(self, *_args):
        return self.answer


@pytest.mark.parametrize(("said", "age"), [("20-30", "20-30"), ("27", ""), ("yaklaşık 40", "")])
def test_age_is_only_told_as_a_range(said, age):
    model = _Model()
    model.answer = '{"age_range": "%s", "expression": "joy", "clothes": "mavi gömlek"}' % said
    assert model.describe_person(__import__("numpy").zeros((40, 40, 3), "uint8")) == {
        "age_range": age, "emotion": "joy", "clothes": "mavi gömlek"}
    assert not any(span.isdigit() for span in vision_prompts.AGES)


def test_a_change_has_to_last_before_the_model_looks():
    watch = SceneWatch(settle_s=0.0)
    assert watch.is_new([EMIR]) or watch.is_new([EMIR])
    watch.described(watch.shown)
    assert not watch.is_new([EMIR])
    assert watch.is_new([]) or watch.is_new([])


def _room(cup=False):
    import cv2
    import numpy as np

    frame = np.full((720, 1280, 3), 120, np.uint8)
    if cup:
        cv2.rectangle(frame, (900, 400), (1000, 520), (20, 20, 20), -1)
    return frame


def test_the_room_is_described_again_when_something_was_put_down():
    watch = SceneWatch(settle_s=2.0, room_after_s=180.0)
    watch.is_new([EMIR], now=0.0)
    watch.described(watch.shown, [EMIR], _room(), now=0.0)
    assert not watch.is_new([EMIR], now=100.0, frame=_room(cup=True))  # too soon after the last description
    assert not watch.is_new([EMIR], now=200.0, frame=_room())
    assert not watch.is_new([EMIR], now=201.0, frame=_room(cup=True))  # a hand passing by looks the same
    assert watch.is_new([EMIR], now=204.0, frame=_room(cup=True))
    watch.described(watch.shown, [EMIR], _room(cup=True), now=204.0)
    assert not watch.is_new([EMIR], now=500.0, frame=_room(cup=True))


def test_somebody_who_moves_does_not_change_the_room():
    there = {**EMIR, "bbox": [880, 380, 1010, 530]}  # the dark patch is their face
    watch = SceneWatch(settle_s=0.0, room_after_s=1.0)
    watch.is_new([there], now=0.0)
    watch.described(watch.shown, [there], _room(), now=0.0)
    for now in (10.0, 20.0, 30.0):
        assert not watch.is_new([there], now=now, frame=_room(cup=True))
