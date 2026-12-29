"""Every drive the Pi starts on its own must end by itself when the Pi goes quiet."""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.agent_core.services.tools.hardware_tools import HardwareToolsMixin
from modules.arduino_serial.contract import (
    DRIVE_TTL_MAX_MS,
    DRIVE_TTL_MIN_MS,
    build_drive_cmd,
    build_simple_cmd,
    drive_ttl_ms,
    validate_arduino_payload,
)
from modules.arduino_serial.xArduinoSerialService import xArduinoSerialService
from modules.autonomy.services.client import ServiceClient
from modules.autonomy.services.topomap_motion_executor import TopomapMotionExecutor


def test_ttl_stays_inside_the_firmware_limits():
    assert drive_ttl_ms(0.0) == DRIVE_TTL_MIN_MS
    assert drive_ttl_ms(1.5) == 1500
    assert drive_ttl_ms(60.0) == DRIVE_TTL_MAX_MS


@pytest.mark.parametrize("direction,sign", [("forward", 1), ("backward", -1)])
def test_agent_drive_lasts_as_long_as_its_steps(direction, sign):
    sent = []
    tool = SimpleNamespace(_send_arduino_request=lambda payload, **_kw: sent.append(payload) or {"ok": True})
    HardwareToolsMixin.move_body(tool, direction, speed=100, steps=200)
    assert sent == [{"cmd": "drive", "value": sign * 100, "ttl_ms": 2000}]
    assert validate_arduino_payload(sent[0]) is None


def test_route_steps_and_client_drives_are_limited():
    client = MagicMock()
    client._arduino_request.return_value = {"ok": True}
    TopomapMotionExecutor({"max_step_duration_s": 2.0}, client=client)._execute_step({"type": "drive", "value": 80})
    assert client._arduino_request.call_args.args[0]["ttl_ms"] == 2000

    real = ServiceClient({})
    real._arduino_request = MagicMock()
    real.drive_robot(80, duration_s=0.5)
    assert real._arduino_request.call_args.args[0]["ttl_ms"] == 500


def test_stop_ignores_the_failure_cooldown_and_retries():
    client = ServiceClient({"arduino": "http://127.0.0.1:1"})
    client._arduino_fail_cooldown_until = float("inf")
    client._post = MagicMock(side_effect=[None, {"ok": True, "resp": {"ok": True}}])
    assert client.stop_motion() is True
    assert client._post.call_count == 2
    client._post = MagicMock(return_value={"ok": True, "resp": {"ok": False, "err": "x"}})
    assert client.stop_motion() is False


@pytest.mark.parametrize("cmd,tried", [
    (build_drive_cmd(0), True), (build_simple_cmd("estop"), True), (build_drive_cmd(50, ttl_ms=500), False),
])
def test_only_stopping_gets_through_the_failure_pause(cmd, tried):
    svc = xArduinoSerialService(config_overrides={
        "transport": "esp_http", "auto_heartbeat": False, "watchdog": {"enabled": False}, "request_max_retries": 0,
    })
    svc._esp_http = MagicMock()
    svc._esp_http.post.return_value = SimpleNamespace(status_code=200, json=lambda: {"ok": True}, text="")
    svc._esp_paused_until = time.monotonic() + 60.0
    if tried:
        svc.request(cmd)
    else:
        with pytest.raises(RuntimeError, match="paused"):
            svc.request(cmd)
    assert svc._esp_http.post.called is tried
    svc.stop()
