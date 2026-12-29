"""The robot looks at the person it sees without being asked: eyes first, the head later, and not without a break.

A small world on a fake clock: one person at a fixed angle, a head that eases like the servos of the firmware,
and a camera on that head which reports the face a moment later.
"""

from __future__ import annotations

import random
import statistics
import time
from types import SimpleNamespace

import numpy as np
import pytest

from modules.vlm_bridge.services.head_control_arbiter import HeadControlArbiter
from modules.vlm_bridge.services.processor_follow import ProcessorFollowMixin
from modules.vlm_bridge.services.soft_gaze import SoftGaze

W, H = 640, 480
FOLLOW = {
    "hfov_deg": 66, "vfov_deg": 52, "gain": 0.6, "camera_on_head": True, "frame_latency_s": 0.15,
    "servo_deg_per_s": 60, "servo_accel_deg_s2": 240, "min_pan": 35, "max_pan": 145, "min_tilt": 65, "max_tilt": 125,
}
GAZE = {
    "enabled": True, "eye_range_deg": 25, "head_from_deg": 8, "head_after_s": 0.35, "lost_s": 2.5, "yield_s": 2.5,
    "aside_every_s": [4, 9], "aside_for_s": [0.5, 1.2], "about_every_s": [6, 18], "about_pan_deg": 28, "about_tilt_deg": 8,
}


class _Processor(ProcessorFollowMixin):
    def __init__(self, head):
        self._follow_cfg, self.head_arbiter = FOLLOW, head
        self._follow_active, self._follow_last_track_ts = False, 0.0


class World:
    def __init__(self, monkeypatch, person=None, seed=1, cfg=None):
        self.now = 1_800_000_000.0
        monkeypatch.setattr(time, "time", lambda: self.now)
        self.person = person  # (pan, tilt) seen from the body, or None
        self.sent, self.eyes, self.log = [], (0.0, 0.0), []
        self.mode, self.broken = "free", False
        self.head = HeadControlArbiter(FOLLOW)
        self.head.set_move_callback(self._move)
        self.processor = _Processor(self.head)
        self.gaze = SoftGaze({**GAZE, **(cfg or {})}, self.processor, rng=random.Random(seed))
        self.gaze.eyes = lambda x, y, hold_s: setattr(self, "eyes", (x, y))
        self.gaze.mode = lambda: self.mode
        self._frames = []

    def _move(self, pan, tilt):
        if self.broken:
            raise RuntimeError("no ESP")
        self.sent.append((round(self.now - 1_800_000_000.0, 2), pan, tilt))

    def _shoot(self):
        """The face as the camera on the head sees it, or nothing when it is outside the picture."""
        if self.person is None:
            return []
        pan, tilt = self.head.position_at(self.now)
        x = (0.5 + (self.person[0] - pan) / 66) * W
        y = (0.5 + (self.person[1] - tilt) / 52) * H
        if not (0 < x < W and 0 < y < H):
            return []
        return [{"label": "person", "name": "Unknown", "bbox": [x - 40, y - 50, x + 40, y + 50]}]

    def run(self, seconds, step=0.05):
        for tick in range(int(seconds / step)):
            self.now += step
            if tick % 3 == 0:
                self._frames.append((self.now + 0.15, self._shoot()))
            while self._frames and self._frames[0][0] <= self.now:
                self.gaze.seen(self._frames.pop(0)[1], (H, W, 3))
            self.gaze.step(self.now)
            self.log.append((self.now - 1_800_000_000.0, self.eyes, self.head.position_at(self.now)))
        return self


def _first(log, test):
    return next(t for t, eyes, head in log if test(eyes, head))


def test_eyes_go_first_and_the_head_follows(monkeypatch):
    world = World(monkeypatch, person=(115, 95), cfg={"aside_every_s": [99, 99]}).run(3)
    eyes_at = _first(world.log, lambda eyes, head: abs(eyes[0]) > 0.5)
    head_at = _first(world.log, lambda eyes, head: head[0] > 92)
    assert eyes_at < 0.4 and 0.2 < head_at - eyes_at < 0.8
    _t, eyes, head = world.log[-1]
    assert head == pytest.approx((115, 95), abs=2.5)  # looks at the person now ...
    assert abs(eyes[0]) < 0.15 and abs(eyes[1]) < 0.15  # ... and the eyes are back in the middle


def test_nobody_has_to_say_follow_me_and_a_few_commands_are_enough(monkeypatch):
    world = World(monkeypatch, person=(115, 95)).run(30)
    assert 1 <= len(world.sent) <= 4


def test_somebody_nearly_in_front_is_followed_by_the_eyes_alone(monkeypatch):
    world = World(monkeypatch, person=(95, 90), cfg={"aside_every_s": [99, 99]}).run(5)
    assert world.sent == []
    assert abs(world.eyes[0]) == pytest.approx(5 / 25, abs=0.05)


def test_the_eyes_turn_to_the_side_the_person_is_on(monkeypatch):
    """The camera's right is the left side of the face for whoever looks at the robot."""
    right = World(monkeypatch, person=(96, 96), cfg={"aside_every_s": [99, 99]}).run(1).eyes
    assert right[0] < 0 < right[1]
    left = World(monkeypatch, person=(84, 84), cfg={"aside_every_s": [99, 99]}).run(1).eyes
    assert left[1] < 0 < left[0]


def test_now_and_then_the_eyes_look_away_but_mostly_at_the_person(monkeypatch):
    world = World(monkeypatch, person=(90, 90)).run(120)
    away = [abs(eyes[0]) > 0.2 for _t, eyes, _head in world.log]
    glances = sum(now and not before for before, now in zip(away, away[1:]))
    assert 10 <= glances <= 28
    assert 0.05 < statistics.mean(away) < 0.25
    assert world.sent == []  # a glance is a matter of the eyes


def test_nobody_there_means_irregular_looks_around(monkeypatch):
    world = World(monkeypatch).run(240)
    times, pans = [t for t, _pan, _tilt in world.sent], [pan for _t, pan, _tilt in world.sent]
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert len(times) >= 8
    assert max(gaps) > 1.5 * min(gaps)  # no metronome
    assert min(pans) < 85 and max(pans) > 95 and len({round(pan) for pan in pans}) > 5
    assert all(35 <= pan <= 145 for pan in pans)


@pytest.mark.parametrize("person", [(115, 95), None])
def test_asleep_or_paused_means_eyes_and_head_stay_alone(monkeypatch, person):
    world = World(monkeypatch, person=person)
    world.mode = "off"
    world.run(60)
    assert world.sent == [] and world.eyes == (0.0, 0.0)


def test_in_a_talk_it_looks_at_people_only(monkeypatch):
    world = World(monkeypatch)
    world.mode = "still"
    assert world.run(60).sent == []
    world.person = (115, 95)
    assert world.run(3).sent


def test_an_order_or_a_gesture_is_not_disturbed(monkeypatch):
    world = World(monkeypatch, person=(115, 95))
    world.head.authorize(95, 90, source="animate", priority=90)
    world.run(2.2)
    assert world.sent == [] and abs(world.eyes[0]) > 0.5
    assert world.run(2).sent


def test_follow_me_drives_the_head_alone_but_the_eyes_still_look(monkeypatch):
    world = World(monkeypatch, person=(115, 95))
    world.processor._follow_active = True
    world.run(3)
    assert world.sent == [] and abs(world.eyes[0]) > 0.5


def test_it_waits_when_the_head_does_not_answer(monkeypatch):
    world = World(monkeypatch, person=(115, 95))
    world.broken = True
    tries = []
    monkeypatch.setattr(world.processor, "_move_head", lambda *a, **k: tries.append(world.now) or {"ok": False, "reason": "move_error"})
    world.run(10)
    assert 2 <= len(tries) <= 6


def test_a_known_face_is_preferred_and_everybody_gets_a_look(monkeypatch):
    world = World(monkeypatch, cfg={"aside_every_s": [1, 1.5], "aside_for_s": [0.3, 0.4]})
    ayse = {"label": "person", "name": "Ayse", "bbox": [200, 200, 260, 280]}
    guest = {"label": "person", "name": "Unknown", "bbox": [360, 180, 460, 320]}
    seen = set()
    for i in range(600):
        world.now += 0.05
        world.gaze.seen([guest, ayse], (H, W, 3))
        world.gaze.step(world.now)
        seen.add(world.gaze.looking_at)
        if i == 0:
            assert world.gaze.looking_at == "Ayse"
    assert {"Ayse", "Unknown"} <= seen


def test_the_brain_may_ask_for_a_look_around(monkeypatch):
    world = World(monkeypatch, cfg={"about_every_s": [500, 500]}).run(5)
    assert world.sent == []
    world.gaze.look_about(3)
    world.run(12)
    assert 2 <= len(world.sent) <= 3


def test_switched_off_in_the_settings(monkeypatch):
    world = World(monkeypatch, person=(115, 95), cfg={"enabled": False}).run(5)
    assert world.sent == [] and world.eyes == (0.0, 0.0)


def test_every_analysed_frame_reaches_the_gaze():
    """The camera loop hands its faces over even when nobody asked for "follow me"."""
    from modules.vlm_bridge.services.processor import VisionProcessor

    vision, got = VisionProcessor({"vision_llm": {"enabled": False}}), []
    vision.soft_gaze = SimpleNamespace(seen=lambda faces, shape: got.append((faces, shape)))
    face = {"bbox": [10, 10, 50, 60], "raw_face": None, "confidence": 0.9}
    vision.people_watch.faces = SimpleNamespace(find_faces=lambda _frame, _closely: [face], known_face_names=[])
    vision.people_watch.list.cfg["decide_within_s"] = 0.0
    frame = np.zeros((H, W, 3), np.uint8)
    vision._analyze_frame(frame, enable_follow=True)
    [([person], shape)] = got
    assert (person["label"], person["bbox"], shape[:2]) == ("person", [10, 10, 50, 60], (H, W))
    vision._analyze_frame(frame, enable_follow=False)  # a single snapshot
    assert len(got) == 1


def test_others_may_ask_who_is_there(monkeypatch):
    world = World(monkeypatch, person=(110, 90))
    world.run(2.0)
    (someone,) = world.gaze.people(world.now)
    assert someone["name"] == "" and someone["pan"] == pytest.approx(110, abs=3)
    assert world.gaze.people(world.now + 3) == []  # not seen for longer than lost_s
