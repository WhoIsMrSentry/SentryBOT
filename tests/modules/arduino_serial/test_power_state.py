"""The battery level reaches the shared state and the brain in one shape, whichever way the board says it."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.arduino_serial.services.power_state import UNKNOWN, PowerState, power_summary
from modules.arduino_serial.xArduinoSerialService import xArduinoSerialService
from modules.gateway.services.bootstrap_hardware import _wire_arduino_power


@pytest.mark.parametrize("msg", [
    {"ok": True, "power": {"src": "battery", "soc_valid": True, "soc": 41.6, "policy": "normal"}},  # power_status, /state
    {"ok": True, "power_src": "battery", "soc": 41.6, "power_policy": "normal"},                       # /healthz
    {"ok": True, "event": "power_source", "src": "battery", "soc": 41.6, "policy": "normal"},
])
def test_every_shape_says_the_same(msg):
    assert power_summary(msg) == {"battery_percent": 42, "power_source": "battery", "power_policy": "normal"}


@pytest.mark.parametrize("msg", [
    {"src": "adapter", "soc": 100.0, "policy": "normal"},  # the board's word for "plugged in"
    {"src": "battery", "soc": None}, {"power": {"src": "battery", "soc_valid": False, "soc": 80.0}}, {"src": "dc", "soc": None},
])
def test_a_level_that_was_not_measured_is_unknown(msg):
    assert power_summary(msg)["battery_percent"] is None


def test_other_messages_say_nothing_about_it():
    assert [power_summary(msg) for msg in (None, {"ok": True, "msg": "hb"}, {"event": "rfid", "uid": "1"}, {"src": "pi"})] == [None] * 4


def test_listeners_hear_changes_only():
    state, heard = PowerState(), []
    state.listen(heard.append)
    assert heard == [UNKNOWN]  # what the last run stored is not the truth of now
    for soc in (15.2, 15.1, 14.0):
        state.learn({"event": "power_warn", "src": "battery", "soc": soc, "policy": "warn"})
    state.learn({"telemetry": True, "src": "battery", "soc": 14.0})  # this line leaves the policy out
    assert [one["battery_percent"] for one in heard] == [None, 15, 14] and heard[-1]["power_policy"] == "warn"


def test_the_board_tells_the_shared_state_and_the_brain():
    svc = xArduinoSerialService({"transport": "serial", "auto_heartbeat": False})
    store, felt = {"battery_percent": 77}, []
    brain = SimpleNamespace(power_changed=felt.append)
    _wire_arduino_power({"arduino": svc, "state_manager": SimpleNamespace(update=store.update), "autonomy": SimpleNamespace(brain=brain)})
    assert store["battery_percent"] is None
    svc._ingest_message({"ok": True, "event": "power_warn", "src": "battery", "soc": 14.0, "policy": "warn"})
    assert (store["battery_percent"], store["power_policy"]) == (14, "warn") and felt[-1]["battery_percent"] == 14
    svc._request_locked = lambda _obj, _timeout=None: {"ok": True, "power": {"src": "adapter", "soc_valid": True, "soc": 100.0, "policy": "normal"}}
    svc.request({"cmd": "power_status"})
    assert store == {"battery_percent": None, "power_source": "adapter", "power_policy": "normal"}
