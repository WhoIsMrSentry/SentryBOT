"""One owner of the look: the brain asks the gaze instead of turning the head at random itself."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from modules.autonomy.services.brain import AutonomyBrain
from modules.autonomy.services.brain_parts.animations import AnimationSupportMixin
from modules.autonomy.services.brain_parts.responses import ResponseTagMixin
from modules.autonomy.services.brain_parts.vision import VisionMixin
from modules.autonomy.services.liveliness import LivelinessScheduler


class _Gaze:
    def __init__(self, looking_at="", active=True):
        self.looking_at, self.active, self.looks = looking_at, active, []

    def look_about(self, times=3):
        self.looks.append(times)
        return self.active


class _Client:
    def __init__(self, heading=None):
        self.moves, self.events, self.animations, self.liveliness = [], [], [], []
        self.head_arbiter = SimpleNamespace(current_position=heading) if heading else None

    def move_head(self, pan, tilt):
        self.moves.append((pan, tilt))

    def queue_action(self, kind, priority=50, payload=None):
        self.moves.append((payload["pan"], payload["tilt"]))

    def push_interaction_event(self, name, data=None):
        self.events.append(name)

    def run_animation(self, name, **_kwargs):
        self.animations.append(name)
        return {"ok": True}

    def set_liveliness(self, _on, **params):
        self.liveliness.append(params)


class _Mood:
    def __getitem__(self, _key):
        return 80

    def get_dominant_emotion(self):
        return "joy"


class _Brain(AnimationSupportMixin, VisionMixin, ResponseTagMixin):
    def __init__(self, gaze=None, heading=None):
        self.client, self.gaze, self.mood = _Client(heading), gaze, _Mood()
        self.state, self._vision_cfg = {"current_pan": 90, "current_tilt": 90}, {}
        self.liveliness = LivelinessScheduler({"while_watching_deg": 1.5})


def test_it_does_not_swing_its_head_past_a_person_it_already_looks_at():
    brain = _Brain(_Gaze("Ayse"))
    for _ in range(20):
        brain._focus_on_target({"label": "person"})
    assert brain.client.moves == [] and brain.client.animations == []
    assert brain.client.events and set(brain.client.events) == {"gesture:blink"}


def test_looking_around_is_done_by_the_gaze():
    brain = _Brain(_Gaze())
    assert brain._trigger_animation("look_around")
    assert brain.gaze.looks == [3] and brain.client.animations == []
    assert brain._trigger_animation("stretch")
    assert brain.client.animations == ["stretch"]


def test_a_gaze_that_rests_leaves_it_to_the_animation():
    brain = _Brain(_Gaze(active=False))
    brain._trigger_animation("look_around")
    assert brain.client.animations == ["look_around"]


def test_idle_eye_play_does_not_fight_with_the_gaze():
    brain = _Brain(_Gaze("Ayse"))
    for _ in range(60):
        brain._perform_eye_saccade()
    assert set(brain.client.events) <= {"gesture:blink", "gesture:double_blink"}


def test_breathing_does_not_pull_the_head_back():
    """The gaze turned the head to 120 degrees; the brain still believed in 90."""
    brain = _Brain(_Gaze("Ayse"), heading={"pan": 120.0, "tilt": 95.0})
    brain._send_liveliness(1.0, brain.liveliness.plan(energy=80, dominant_emotion="joy"))
    sent = brain.client.liveliness[0]
    assert sent.get("pan_center") is None and sent.get("tilt_center") is None


def test_breathing_is_smaller_while_it_looks_at_somebody():
    scheduler = LivelinessScheduler({"while_watching_deg": 1.5})
    assert scheduler.plan(energy=80, dominant_emotion="joy")["amplitude_deg"] > 4
    assert scheduler.plan(energy=80, dominant_emotion="joy", watching=True)["amplitude_deg"] == 1.5
    assert scheduler.plan(energy=0, dominant_emotion="tired", watching=True)["amplitude_deg"] < 1.5


@pytest.mark.parametrize("act, first", [
    (lambda brain: brain._servo_nod(0.5), (120, 85)),
    (lambda brain: brain._servo_shake(0.5), (108, 95)),
    (lambda brain: brain._servo_pan_relative(18), (138, 95)),
    (lambda brain: brain._servo_tilt_absolute(70), (120, 70)),
])
def test_gestures_start_where_the_head_is(monkeypatch, act, first):
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    brain = _Brain(heading={"pan": 120.0, "tilt": 95.0})
    act(brain)
    assert brain.client.moves[0] == first


def test_the_brain_tells_the_gaze_what_is_going_on():
    brain = SimpleNamespace(state={}, _known_mode="", behavior_composer=None, _conversation_active=lambda: False)
    mode = lambda: AutonomyBrain.gaze_mode(brain)  # noqa: E731
    assert mode() == "free"
    brain._conversation_active = lambda: True
    assert mode() == "still"
    brain.behavior_composer = SimpleNamespace(is_pose_locked=lambda: True)
    assert mode() == "off"
    brain.behavior_composer, brain._known_mode = None, "maintenance"
    assert mode() == "off"
    brain._known_mode, brain.state = "", {"is_sleeping": True}
    assert mode() == "off"
