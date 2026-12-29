"""The gaze gets its eyes, its brain and its loop from the gateway."""

from __future__ import annotations

from types import SimpleNamespace

from modules.gateway.services import bootstrap_ai


class _Gaze:
    eyes = mode = None
    running = False

    def start(self):
        self.running = True

    def stop(self):
        self.running = False


def _started():
    gaze, handlers = _Gaze(), []
    return gaze, handlers, {
        "vlm_bridge": SimpleNamespace(soft_gaze=gaze),
        "autonomy": SimpleNamespace(brain=SimpleNamespace(gaze=None, gaze_mode=lambda: "still")),
        "oled_faces": SimpleNamespace(look_at=lambda x, y, hold_s: (x, y), on_gesture_event=lambda *_a: None),
        "interactions": SimpleNamespace(register_event_handler=handlers.append),
    }


def test_eyes_brain_and_loop_are_connected(monkeypatch):
    monkeypatch.setattr(bootstrap_ai, "_should_autostart_services", lambda: True)
    gaze, handlers, started = _started()
    bootstrap_ai._wire_soft_gaze(started)
    assert gaze.eyes(0.5, 0.1, 1.0) == (0.5, 0.1)
    assert gaze.mode() == "still"
    assert started["autonomy"].brain.gaze is gaze
    assert handlers == [started["oled_faces"].on_gesture_event]
    assert gaze.running
    for hook in started["_cleanup_hooks"]:
        hook()
    assert not gaze.running


def test_no_camera_module_or_no_autostart_is_no_error(monkeypatch):
    monkeypatch.setattr(bootstrap_ai, "_should_autostart_services", lambda: False)
    bootstrap_ai._wire_soft_gaze({})
    gaze, _handlers, started = _started()
    started["oled_faces"] = {"kind": "stub"}
    bootstrap_ai._wire_soft_gaze(started)
    assert not gaze.running and gaze.eyes is None


def test_the_finder_writes_things_down_as_long_as_the_robot_runs(monkeypatch):
    finder = _Gaze()
    started = {"vlm_bridge": SimpleNamespace(object_finder=finder)}
    monkeypatch.setattr(bootstrap_ai, "_should_autostart_services", lambda: False)
    bootstrap_ai._wire_object_finder({})
    bootstrap_ai._wire_object_finder(started)
    assert not finder.running
    monkeypatch.setattr(bootstrap_ai, "_should_autostart_services", lambda: True)
    bootstrap_ai._wire_object_finder(started)
    assert finder.running
    for hook in started["_cleanup_hooks"]:
        hook()
    assert not finder.running
