"""Head moves from the first request to the frame the ESP receives, with every real layer in between."""
from __future__ import annotations

import threading
import time

import pytest

from modules.arduino_serial.xArduinoSerialService import xArduinoSerialService
from modules.gateway.services.bootstrap_ai import make_track_callback
from modules.vlm_bridge.services import head_control_arbiter as arbiter_module
from modules.vlm_bridge.services import processor_follow as follow_module
from modules.vlm_bridge.services.head_control_arbiter import HeadControlArbiter
from modules.vlm_bridge.services.processor_follow import ProcessorFollowMixin

FRAME = (480, 640, 3)
HFOV = 66.0
FOLLOW = {
    "track_interval_s": 0.0, "hfov_deg": HFOV, "vfov_deg": 52.0, "gain": 0.6, "frame_latency_s": 0.15,
    "servo_deg_per_s": 60.0, "sweep_after_lost_frames": 1, "sweep_max_steps": 3,
}


class _Follower(ProcessorFollowMixin):
    """The follow part of VisionProcessor, wired the way the gateway wires it."""

    def __init__(self, arbiter, send):
        self._follow_cfg = dict(FOLLOW)
        self.head_arbiter = arbiter
        self.set_track_callback(send)
        arbiter.set_move_callback(self._send_track)
        self._follow_active = True
        self._follow_target, self._follow_owner = "Emir", True
        self._follow_tracker = self._follow_current_bbox = None
        self._follow_last_track_ts = 0.0
        self._follow_lost_frames = 0


def _face(dx_deg: float, dy_deg: float = 0.0) -> dict:
    cx = 320 + dx_deg / HFOV * 640
    cy = 240 + dy_deg / 52.0 * 480
    return {"bbox": [cx - 20, cy - 20, cx + 20, cy + 20]}


@pytest.fixture
def esp(sim):
    svc = xArduinoSerialService(config_overrides={
        "transport": "esp_http", "auto_heartbeat": False, "watchdog": {"enabled": False},
        "esp_base_url": f"{sim.base_url}/arduino",
    })
    yield svc
    svc.stop()


def _wire(esp, **cfg):
    arbiter = HeadControlArbiter({**FOLLOW, "max_rate_hz": 1000.0, "deadband_deg": 0.1, **cfg})
    esp.set_head_arbiter(arbiter)
    return arbiter, _Follower(arbiter, make_track_callback(esp))


def test_every_follow_command_reaches_the_esp(sim, esp):
    _arbiter, follower = _wire(esp)
    for i in range(20):
        follower._drive_follow(_face(25.0 if i % 2 else -25.0), FRAME)
        time.sleep(0.003)
    frames = sim.esp_commands("track")
    assert len(frames) == 20
    assert all("drive" not in h.body for h in frames), "a glance must not stop the wheels"


def test_single_move_goes_to_the_full_target_in_one_frame(sim, esp):
    arbiter, _ = _wire(esp)
    assert arbiter.move(pan=120, tilt=80, source="agent_core", priority=65)["ok"]
    (frame,) = sim.esp_commands()
    assert (frame.body["head_pan"], frame.body["head_tilt"]) == (120.0, 80.0)


def test_direct_transport_move_is_arbitrated_once(sim, esp):
    _wire(esp)
    esp.track(head_pan=70.0, head_tilt=95.0)
    (frame,) = sim.esp_commands()
    assert frame.body["head_pan"] == 70.0


def test_lost_move_is_reported_and_can_be_repeated(sim, esp):
    arbiter, _ = _wire(esp)
    sim.responses["/arduino/request"] = {"ok": True, "resp": {"ok": False, "err": "estopped"}}
    assert arbiter.move(pan=120, tilt=90)["reason"] == "move_error"
    sim.responses.clear()
    assert arbiter.move(pan=120, tilt=90)["ok"]


def test_a_move_refused_by_the_esp_is_not_believed(sim, esp):
    """During an e-stop the ESP answers, but the head stands still."""
    arbiter, _ = _wire(esp)
    sim.responses["/arduino/request"] = {"ok": True, "resp": {"ok": False, "err": "estopped"}}
    assert esp.track(head_pan=130.0, head_tilt=90.0, source="animate")["ok"] is False
    assert arbiter.current_position["pan"] == 90.0
    sim.responses.clear()
    assert esp.track(head_pan=130.0, head_tilt=90.0, source="animate")["ok"]
    assert arbiter.current_position["pan"] == 130.0


def test_a_lost_glance_does_not_erase_the_animation_that_came_after_it(sim, esp, monkeypatch):
    arbiter, _ = _wire(esp)
    waiting, sent = threading.Event(), []

    def slow(obj, _timeout=None):
        sent.append(obj["head_pan"])
        if len(sent) == 1:
            waiting.wait(3.0)
            raise TimeoutError("no answer")
        return {"ok": True}

    monkeypatch.setattr(esp, "_request_locked", slow)
    glance = threading.Thread(target=arbiter.move, kwargs={"pan": 60, "tilt": 90, "source": "vlm_interest", "priority": 50})
    glance.start()
    assert sim.wait_for(lambda: sent == [60.0])
    animation = threading.Thread(target=esp.track, kwargs={"head_pan": 130.0, "head_tilt": 90.0, "source": "animate"})
    animation.start()
    assert sim.wait_for(lambda: arbiter.current_position["pan"] == 130.0)
    waiting.set()
    glance.join(3.0)
    animation.join(3.0)
    assert sent == [60.0, 130.0]
    assert arbiter.current_position["pan"] == 130.0


def test_urgent_source_does_not_wait_for_the_rate_limit():
    arbiter = HeadControlArbiter({"max_rate_hz": 1.0})
    assert arbiter.move(100, 90, source="autonomy", priority=30)["ok"]
    assert arbiter.move(80, 90, source="autonomy", priority=30)["reason"] == "rate_limited"
    assert arbiter.move(60, 90, source="safety", priority=95)["ok"]


class _Clock:
    """Virtual time for both the arbiter and the follow loop."""

    def __init__(self, monkeypatch):
        self.now = 1000.0
        for module in (arbiter_module, follow_module):
            monkeypatch.setattr(module, "time", self)

    def time(self):
        return self.now

    monotonic = time


def _track_person(monkeypatch, person_at, *, latency, servo_speed, seconds=6.0, hz=8.0):
    """Closed loop: the camera sits on a head that eases at servo_speed; returns (time, person, head)."""
    clock = _Clock(monkeypatch)
    arbiter = HeadControlArbiter({**FOLLOW, "max_rate_hz": 1000.0})
    command = {"pan": 90.0}
    follower = _Follower(arbiter, lambda head_pan, head_tilt: command.update(pan=head_pan))
    follower._last_target_dir_x = 1
    head, history, dt = 90.0, [], 0.01
    lag = round(latency / dt)
    next_frame = clock.now
    start = clock.now
    while clock.now - start < seconds:
        head += max(-servo_speed * dt, min(servo_speed * dt, command["pan"] - head))
        history.append((clock.now - start, person_at(clock.now - start), head))
        if clock.now >= next_frame and len(history) > lag:
            next_frame += 1.0 / hz
            _t, seen_person, seen_head = history[-1 - lag]
            offset = seen_person - seen_head
            if abs(offset) < HFOV / 2:
                follower._drive_follow(_face(offset), FRAME)
        clock.now += dt
    return history


@pytest.mark.parametrize("latency", [0.05, 0.15, 0.35])
@pytest.mark.parametrize("servo_speed", [40.0, 60.0, 90.0])
def test_follow_settles_on_a_still_person_without_swinging(monkeypatch, latency, servo_speed):
    path = _track_person(monkeypatch, lambda _t: 118.0, latency=latency, servo_speed=servo_speed)
    assert max(h for _t, _p, h in path) < 118.0 + 7.0, "overshoot"
    assert all(abs(h - 118.0) < 3.5 for t, _p, h in path if t > 2.5)


def test_follow_keeps_a_walking_person_in_view(monkeypatch):
    path = _track_person(monkeypatch, lambda t: 70.0 + 10.0 * t, latency=0.15, servo_speed=60.0, seconds=6.0)
    assert max(abs(p - h) for t, p, h in path if t > 2.0) < 12.0


def test_head_returns_to_the_centre_when_the_person_is_gone(monkeypatch):
    clock = _Clock(monkeypatch)
    arbiter = HeadControlArbiter({**FOLLOW, "max_rate_hz": 1000.0})
    sent = []
    follower = _Follower(arbiter, lambda head_pan, head_tilt: sent.append(head_pan))
    for _ in range(10):
        follower._drive_follow(_face(28.0), FRAME)
        clock.now += 0.5
    assert sent[-1] > 110
    for _ in range(40):
        follower._sweep_on_target_lost()
        clock.now += 0.5
    assert abs(sent[-1] - 90.0) < 1.0
    quiet = len(sent)
    for _ in range(10):
        follower._sweep_on_target_lost()
        clock.now += 0.5
    assert len(sent) == quiet
