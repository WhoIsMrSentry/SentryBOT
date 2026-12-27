"""Dances and tricks: they play to the end, with whatever takes part, and tell the truth about the body."""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.expression.animate.api.router import get_router
from modules.expression.animate.xAnimateService import xAnimateService
from modules.vlm_bridge.services.head_control_arbiter import HeadControlArbiter
from modules.visual_output.neopixel.services.animations import ANIMATIONS
from modules.visual_output.oled_faces.services.catalog_registry import MOTOR_GESTURES, MOTOR_MOODS, MOTOR_VIBES

SHOWS = ("dance_sway", "dance_robot", "trick_sneeze", "trick_dizzy")
OFFERED = SHOWS + ("stretch", "look_around")


class Body:
    """Board, ears, eyes and lights that write down what they are asked for."""

    def __init__(self, answer=None) -> None:
        self.poses, self.ears, self.eyes, self.lights, self.melodies = [], [], [], [], []
        self.answer = answer or (lambda: {"ok": True})

    def set_pose(self, pose, duration_ms=None, source=""):
        self.poses.append(list(pose))
        return self.answer()

    def sound_play(self, name):
        self.melodies.append(name)

    def set_angles(self, left, right):
        self.ears.append((left, right))

    def apply_manual(self, mode, name, duration_s=None):
        self.eyes.append((mode, name))

    def animate(self, name, **_how):
        self.lights.append(name)


def _show(body: Body, **cfg) -> xAnimateService:
    anim = xAnimateService(serial=body, ears=body, config_overrides=cfg)
    anim.attach_oled(body)
    anim.attach_neopixel(body)
    return anim


def _wait_for_the_end(anim: xAnimateService, seconds: float = 5.0) -> None:
    end = time.monotonic() + seconds
    while anim.status()["running"] and time.monotonic() < end:
        time.sleep(0.01)


@pytest.mark.parametrize("name", SHOWS)
def test_every_show_plays_with_all_parts(name) -> None:
    body = Body()
    anim = _show(body)
    assert anim.run(name, speed=10.0) is True

    steps = anim.load(name)["steps"]
    assert len(body.poses) == sum(step["pose"][0] is not None for step in steps)
    assert len(body.ears) == len(steps)
    assert body.poses[-1] == [90, 90, 90, 90]
    assert body.melodies and set(body.melodies) <= {"walle", "bb8", "bb8_1", "bb8_2", "bb8_3"}
    known = {"gesture": MOTOR_GESTURES, "bitmap": MOTOR_MOODS, "vibe": MOTOR_VIBES}
    assert body.eyes and all(eyes in known[mode] for mode, eyes in body.eyes)
    assert body.lights and set(body.lights) <= set(ANIMATIONS)


@pytest.mark.parametrize("name", OFFERED)
def test_the_head_can_follow_every_pose(name) -> None:
    """Inside its limits, and with time enough for servos that ease and turn 60 degrees in a second."""
    head = HeadControlArbiter({"servo_deg_per_s": 60.0, "servo_accel_deg_s2": 240.0, "max_rate_hz": 100.0})
    now, target = 1000.0, (90.0, 90.0)
    with patch("modules.vlm_bridge.services.head_control_arbiter.time.time", lambda: now):
        for step in _show(Body()).load(name)["steps"]:
            pan, tilt = step["pose"][:2]
            if pan is not None:
                short = max(abs(is_at - want) for is_at, want in zip(head.position_at(now), target))
                assert short < 9, f"{short:.0f} degrees short of {target}"
                assert head.min_pan <= pan <= head.max_pan and head.min_tilt <= tilt <= head.max_tilt
                assert head.move(pan, tilt, source="animate").get("reason") in (None, "ok", "deadband")
                target = (pan, tilt)
            now += (step.get("duration_ms", 0) + step.get("hold_ms", 0)) / 1000.0


def test_a_dance_is_one_of_the_dances_and_not_the_same_twice() -> None:
    anim = _show(Body())
    picked = [anim.pick("dance") for _ in range(8)]
    assert set(picked) == {"dance_sway", "dance_robot"}
    assert all(one != other for one, other in zip(picked, picked[1:]))
    assert anim.pick("sit") == "sit" and anim.pick("nothing") == "nothing"


def test_without_the_board_the_show_goes_on_and_says_so() -> None:
    def away():
        raise RuntimeError("ESP bridge paused (unreachable); retry in 5s")

    body = Body(away)
    anim = _show(body)
    begun = anim.begin("trick_dizzy", speed=10.0)
    _wait_for_the_end(anim)

    assert begun["ok"] is False and begun["status"] == "running" and "unreachable" in begun["reason"]
    assert len(body.ears) == len(anim.load("trick_dizzy")["steps"]) and body.eyes and body.lights
    assert body.melodies == []


def test_an_emergency_stop_ends_it() -> None:
    body = Body(lambda: {"ok": False, "err": "estopped"})
    assert _show(body).run("dance", speed=10.0) is False
    assert len(body.poses) == 1


def test_a_pose_that_changes_nothing_is_no_failure() -> None:
    def there_already():
        raise RuntimeError("Head movement denied by arbiter: deadband (source=animate, pan=90, tilt=90)")

    assert _show(Body(there_already)).run("trick_sneeze", speed=10.0) is True


def test_no_gaze_pulls_the_head_away_during_a_show() -> None:
    head = HeadControlArbiter()
    anim = _show(Body())
    anim.attach_head(head)
    anim.begin("dance", speed=1.0)
    assert head.move(120, 90, source="autonomy")["reason"] == "source_locked"
    assert head.move(120, 90, source="manual", priority=100)["ok"]
    anim.stop_run()
    time.sleep(0.15)
    assert head.move(60, 90, source="autonomy")["ok"]


def test_the_route_answers_at_once_when_asked() -> None:
    anim = _show(Body())
    app = FastAPI()
    app.include_router(get_router(anim))
    client = TestClient(app)

    asked = time.monotonic()
    answer = client.post("/animate/run", params={"name": "dance", "wait": False}).json()
    assert time.monotonic() - asked < 1.0
    assert answer["ok"] and answer["status"] == "running" and answer["duration_s"] > 5
    status = client.get("/animate/status").json()
    assert status["name"] == answer["name"] and "dans" in status["title"]
    client.post("/animate/stop")
    assert client.get("/animate/status").json()["title"] == ""


def test_the_brain_starts_it_with_a_short_wait() -> None:
    from modules.autonomy.services.client_parts.client_hardware import ClientHardwareMixin

    asked = []
    client = SimpleNamespace(_post=lambda *path, **how: asked.append((path, how)) or {"ok": True})
    assert ClientHardwareMixin.run_animation(client, "dance")["ok"]
    assert asked[0][0] == ("animate", "/run") and asked[0][1]["params"]["wait"] is False
