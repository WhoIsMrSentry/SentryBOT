"""A person chooses the face of the robot, one eye or both, or draws on the display."""

from __future__ import annotations

import base64
import time

import pytest

pytest.importorskip("PIL")

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from modules.visual_output.oled_faces.api.router import get_router
from modules.visual_output.oled_faces.config_loader import load_config
from modules.visual_output.oled_faces.services.eyes.moods import MOODS
from modules.visual_output.oled_faces.services.face_pictures import mood_pictures, pack, unpack
from modules.visual_output.oled_faces.services.pi_ssd1306_driver import PiSsd1306Driver
from modules.visual_output.oled_faces.xOledFacesService import xOledFacesService

from .test_talking_face import Face

STAYS_S = 60.0


def _drawing():
    image = Image.new("1", (128, 64), 0)
    for x, y in ((0, 0), (127, 0), (3, 9), (64, 31), (127, 63)):
        image.putpixel((x, y), 1)
    return image


def _halves(image):
    return image.crop((0, 0, 64, 64)).tobytes(), image.crop((64, 0, 128, 64)).tobytes()


def _face(mood):
    face = Face()
    face.engine.set_mood(mood)
    return _halves(face.run(2.0))


def test_a_picture_is_packed_as_the_display_takes_it():
    driver = PiSsd1306Driver({"enabled": False})
    driver.show_pil_image(_drawing())
    assert base64.b64decode(pack(_drawing())) == driver.frame_bytes()
    assert unpack(pack(_drawing())).tobytes() == _drawing().tobytes()
    for wrong in ("AAAA", "no picture!"):
        with pytest.raises(ValueError):
            unpack(wrong)


def test_each_eye_can_have_its_own_mood():
    face = Face()
    assert face.engine.ask_eyes("happy", "surprised", STAYS_S)
    left, right = _halves(face.run(2.0))
    assert left == _face("happy")[0] and right == _face("surprised")[1]
    assert not face.engine.ask_eyes("happy", "bordo", STAYS_S)


def test_a_new_mood_of_the_robot_waits_behind_the_asked_face():
    face = Face()
    face.engine.ask_eyes("happy", "happy", STAYS_S)
    face.engine.set_mood("angry")
    face.engine.set_vibe("cylon")
    assert _halves(face.run(2.0)) == _face("happy")
    face.engine.as_usual()
    assert _halves(face.run(2.0)) == _face("angry")


def test_the_robot_still_shows_that_it_thinks_and_talks():
    face = Face()
    face.engine.ask_picture(_drawing(), STAYS_S)
    assert face.run(0.2).tobytes() == _drawing().tobytes()
    face.engine.set_activity("thinking")
    assert face.run(1.0).tobytes() != _drawing().tobytes()
    face.engine.set_activity("idle")
    assert face.run(1.0).tobytes() == _drawing().tobytes()
    face.voice = 0.8
    assert face.mouth() > 3
    face.voice = None
    assert face.run(2.0).tobytes() == _drawing().tobytes()


def test_the_asked_face_ends_by_itself():
    face = Face()
    face.engine.ask_eyes("happy", "happy", 3.0)
    assert face.engine.asked() is not None
    face.run(4.0)
    assert _halves(face.run(1.0)) == _face("neutral")


def test_every_mood_has_a_picture():
    pictures = {one["name"]: one for one in mood_pictures()}
    assert set(pictures) == set(MOODS)
    assert len({one["picture"] for one in pictures.values()}) == len(MOODS)  # no two look the same
    assert pictures["happy"]["single"] and not pictures["cool"]["single"] and not pictures["devil"]["single"]


@pytest.fixture
def service():
    made = xOledFacesService(cfg=load_config(overrides={"display": {"enabled": True, "bus": 99}}))
    made.start()
    yield made
    made.stop()


def test_the_page_can_ask_for_faces_and_drawings(service):
    app = FastAPI()
    app.include_router(get_router(service))
    client = TestClient(app)
    ask = lambda **body: client.post("/oled_faces/order", json=body)  # noqa: E731
    assert ask(left="happy", right="cat").json() == {"ok": True, "error": None, "asked": {"left": "happy", "right": "cat"}}
    assert service.frame_snapshot(include_pixels=False)["asked"] == {"left": "happy", "right": "cat"}
    assert ask(picture=pack(_drawing())).json()["asked"] == {"picture": True}
    end = time.monotonic() + 2.0
    while service.frame_snapshot()["frame_b64"] != pack(_drawing()) and time.monotonic() < end:
        time.sleep(0.02)
    assert service.frame_snapshot()["frame_b64"] == pack(_drawing())
    assert ask(as_usual=True).json()["asked"] is None
    assert ask(left="bordo", right="happy").json()["error"] == "unknown face"
    assert ask(picture="AAAA").json()["error"] == "not a picture of this display"
    for wrong in ({}, {"left": "happy"}, {"left": "happy", "right": "happy", "as_usual": True}):
        assert ask(**wrong).status_code == 422


def test_a_move_asked_for_twice_is_made_twice(service, monkeypatch):
    made = []
    monkeypatch.setattr(service.display, "apply", lambda mode, name: made.append((mode, name)) or True)
    for _ in range(2):
        assert service.apply_manual("gesture", "nod")["ok"]
    assert made == [("gesture", "nod")] * 2


def test_without_a_running_display_the_answer_is_no():
    service = xOledFacesService(cfg=load_config(overrides={"display": {"enabled": False}}))
    assert service.order(eyes=("happy", "happy")) == {"ok": False, "error": "engine not started", "asked": None}
