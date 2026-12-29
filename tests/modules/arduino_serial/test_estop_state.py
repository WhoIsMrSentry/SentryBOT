"""The Pi knows from the board itself whether the robot is stopped."""

from __future__ import annotations

import pytest

from modules.arduino_serial.services.estop_state import EstopState
from modules.arduino_serial.xArduinoSerialService import xArduinoSerialService
from modules.gateway.services.bootstrap_hardware import _wire_arduino_estop


@pytest.mark.parametrize(
    "msg, stopped",
    [
        ({"ok": True, "event": "estop", "reason": "tilt"}, True),
        ({"ok": True, "telemetry": True, "estop": True}, True),
        ({"ok": True, "msg": "estopped"}, True),
        ({"ok": False, "err": "estopped"}, True),
        ({"ok": True, "msg": "estop_cleared"}, False),
        ({"ok": True, "mode": "stand", "estop": False}, False),
        ({"ok": True, "msg": "hb"}, None),
        ("not a message", None),
    ],
)
def test_what_the_board_says(msg, stopped):
    state = EstopState()
    state.learn(msg)
    assert state.value is stopped


def test_listeners_hear_changes_only():
    state, heard = EstopState(), []
    state.learn({"estop": True})
    state.listen(heard.append)
    state.learn({"estop": True})
    state.learn({"msg": "hb"})
    state.learn({"estop": False})
    assert heard == [True, False]


def _service(transport="esp_http"):
    return xArduinoSerialService(config_overrides={"transport": transport, "watchdog": {"enabled": False}})


def test_asks_again_only_while_stopped_or_unknown():
    svc, answers = _service(), [{"estop": True}, {"estop": True}, {"estop": False}]
    svc._esp_get = lambda path, **_kw: answers.pop(0)
    due = svc._refresh_estop_if_due(100.0, 0.0)
    assert svc.estop_state.value is True and due == 101.0
    assert svc._refresh_estop_if_due(100.5, due) == due and len(answers) == 2, "not due yet"
    due = svc._refresh_estop_if_due(101.0, due)
    svc._refresh_estop_if_due(102.0, due)  # armed at the menu of the board, which sends no event
    assert svc.estop_state.value is False
    svc._refresh_estop_if_due(200.0, 0.0)
    assert answers == []


def test_a_dead_link_does_not_break_the_loop():
    svc = _service()

    def gone(*_a, **_kw):
        raise RuntimeError("no link")

    svc._esp_get = gone
    assert svc._refresh_estop_if_due(100.0, 0.0) == 101.0
    assert svc.estop_state.value is None


def test_over_the_cable_it_waits_its_turn():
    svc, asked = _service("serial"), []
    svc.request = lambda obj, **_kw: asked.append(obj)
    svc._refresh_estop_if_due(100.0, 0.0)
    assert asked == [{"cmd": "get_state"}]


class _Store(dict):
    def update(self, patch):  # type: ignore[override]
        super().update(patch)


def test_shared_state_follows_the_board():
    svc, store = _service(), _Store(estop=True, operational="active")
    _wire_arduino_estop({"arduino": svc, "state_manager": store})
    assert store["estop"] is None, "what the last run stored is not the truth of now"
    svc._ingest_message({"ok": True, "event": "estop", "reason": "button"})
    assert (store["estop"], store["operational"]) == (True, "estop")
    svc._ingest_message({"ok": True, "msg": "estop_cleared"})
    assert (store["estop"], store["operational"]) == (False, "active")


def test_a_silent_cable_is_not_asked():
    state = EstopState()
    state.learn({"cmd": "hello"})  # our own words coming back
    assert state.heard is False
    state.learn({"ok": True, "msg": "hb"})
    assert state.heard is True and state.value is None
