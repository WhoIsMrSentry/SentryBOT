"""While the robot speaks its mouth moves with the sound, and it does not look as if it were still thinking."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("PIL")

from modules.visual_output.oled_faces.config_loader import load_config
from modules.visual_output.oled_faces.services.eyes.engine import EyeEngine
from modules.visual_output.oled_faces.services.face_coordinator import FaceCoordinator
from modules.visual_output.oled_faces.services.mapper import FaceMapper, OledAction
from modules.visual_output.oled_faces.xOledFacesService import xOledFacesService


class Face:
    """The eye engine on a fake clock, with a voice that can be set."""

    def __init__(self, **kwargs):
        self.voice, self.now = None, time.monotonic()
        self.engine = EyeEngine(lambda image: None, widgets=False, voice=lambda _at: self.voice, **kwargs)
        self.engine._next_blink = self.engine._next_idle = 1e9

    def run(self, seconds):
        for _ in range(int(seconds * 25)):
            self.now += 0.04
            self.engine._step(self.now, 0.04)
        return self.engine._render(self.now)

    def lit(self, image, top, bottom):
        """Lit pixels between two rows."""
        return sum(image.getpixel((x, y)) != 0 for x in range(128) for y in range(top, bottom))

    def mouth(self):
        """How far the mouth is open, in rows."""
        image = self.run(0.3)
        below_the_eyes = 52 if self.voice is None else 46  # they make room for the mouth
        rows = [y for y in range(below_the_eyes, 64) if any(image.getpixel((x, y)) for x in range(128))]
        return len(rows)


def test_no_mouth_while_silent():
    assert Face().mouth() == 0


def test_the_mouth_opens_with_the_loudness():
    face, opening = Face(), []
    for level in (0.0, 0.3, 0.6, 1.0):
        face.voice = level
        opening.append(face.mouth())
    assert 1 <= opening[0] <= 3  # closed lips
    assert opening == sorted(opening) and opening[-1] >= opening[0] + 7


def test_the_mouth_closes_between_words_and_goes_when_the_robot_is_done():
    face = Face()
    face.voice = 1.0
    open_ = face.mouth()
    face.voice = 0.0
    assert face.mouth() <= 3 < open_
    face.voice = None
    assert face.mouth() == 0


def test_eyes_stay_visible_above_the_mouth():
    face = Face()
    face.voice = 1.0
    image = face.run(1.0)
    assert face.lit(image, 8, 44) > 1000
    assert face.lit(image, 43, 46) == 0  # a gap between the eyes and the mouth


def test_speaking_ends_the_thinking_face():
    """The question is answered: no more dots above the head, and the mood from before is back."""
    face = Face()
    face.engine.set_mood("happy")
    face.run(1)
    face.engine.set_activity("thinking")
    face.run(1)
    assert face.engine.mood == "focused"
    face.voice = 0.5
    face.run(1)
    assert face.engine.mood == "happy"
    quiet = Face()
    quiet.engine.set_mood("happy")
    quiet.voice = 0.5
    quiet.run(1)
    assert face.lit(face.run(0.2), 0, 8) == quiet.lit(quiet.run(0.2), 0, 8)


def test_the_mood_returns_when_an_activity_ends():
    face = Face()
    face.engine.set_mood("happy")
    face.run(1)
    face.engine.set_activity("thinking")
    face.run(1)
    face.engine.set_activity("idle")
    face.run(1)
    assert face.engine.mood == "happy"


def test_a_new_mood_during_an_activity_is_kept():
    face = Face()
    face.engine.set_activity("listening")
    face.run(1)
    face.engine.set_mood("sad")
    face.run(1)
    face.engine.set_activity("idle")
    face.run(1)
    assert face.engine.mood == "sad"


@pytest.mark.parametrize("busy", ["listening", "speaking"])
def test_the_eyes_look_at_the_person_while_listening_and_speaking(busy):
    face = Face()
    if busy == "listening":
        face.engine.set_activity("listening")
    else:
        face.voice = 0.4
    face.engine.set_gaze(12.0, 0.0, hold_s=30)
    face.run(1)
    assert face.engine.gx == pytest.approx(12.0, abs=3)


def test_what_the_robot_says_takes_the_place_of_what_it_heard():
    face = Face()
    face.engine.set_stt_text("saat kac", duration_s=60)
    face.engine._subtitle_expiry = 1e9
    assert face.lit(face.run(0.2), 50, 51) == 128  # the line above the text
    face.voice = 0.0
    assert face.lit(face.run(0.4), 50, 51) < 128


def test_the_speaking_event_does_not_bring_the_thinking_face_back():
    cfg = load_config()
    coordinator = FaceCoordinator(FaceMapper(cfg), cfg)
    decision = coordinator.on_event("emotion:speaking", OledAction("animation", "thinking"), 65)
    assert decision.apply is False


def test_the_service_turns_a_direction_into_eye_pixels():
    service = xOledFacesService(cfg=load_config())
    service.look_at(1.0, -1.0, 2.0)  # without a display: nothing to do, no error
    engine = EyeEngine(lambda image: None)
    service.display._engine = engine
    service.look_at(-0.5, 1.0, 2.0)
    assert (engine.look_x, engine.look_y) == (-8.0, 7.0)
    assert engine._next_idle > time.monotonic() + 1.5


def test_a_gesture_event_of_the_brain_reaches_the_eyes():
    service = xOledFacesService(cfg=load_config())
    service.display._engine = engine = EyeEngine(lambda image: None)
    service.on_gesture_event("gesture:nod", {})
    assert engine._gesture["kind"] == "nod"
    engine._gesture = None
    service.on_gesture_event("emotion:joy", {})  # comes over the expression service already
    assert engine._gesture is None and engine.mood == "neutral"
