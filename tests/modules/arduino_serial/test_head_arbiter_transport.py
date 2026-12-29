from __future__ import annotations

import pytest

from modules.arduino_serial.head_arbiter_integration import HeadArbiterTransportWrapper
from modules.arduino_serial.xArduinoSerialService import xArduinoSerialService
from modules.vlm_bridge.services.head_control_arbiter import HeadControlArbiter


class _FakeArbiter:
    def __init__(self, allow: bool = True):
        self.allow = allow
        self.calls: list[dict] = []
        self.current_position = {"pan": 90.0, "tilt": 90.0}

    def authorize(self, pan=None, tilt=None, source="autonomy", priority=30):
        self.calls.append({"pan": pan, "tilt": tilt, "source": source, "priority": priority})
        if self.allow:
            return {"ok": True, "pan": pan, "tilt": tilt}
        return {"ok": False, "reason": "resource_locked"}


def _wrapper(arbiter) -> HeadArbiterTransportWrapper:
    return HeadArbiterTransportWrapper(head_arbiter=arbiter, enable=True)


def test_set_servo_pan_tilt_is_gated_by_arbiter():
    arb = _FakeArbiter()
    w = _wrapper(arb)
    cmd = {"cmd": "set_servo", "index": 0, "deg": 100.0}
    assert w.is_head_command(cmd) is True
    wrapped = w.wrap_command(cmd, source="animate")
    assert wrapped["deg"] == 100.0
    assert (arb.calls[-1]["pan"], arb.calls[-1]["tilt"]) == (100.0, 90.0)
    assert arb.calls[-1]["priority"] == 90


def test_set_servo_denial_raises_instead_of_bypassing():
    w = _wrapper(_FakeArbiter(allow=False))
    try:
        w.wrap_command({"cmd": "set_servo", "index": 1, "deg": 80.0}, source="autonomy")
        raised = False
    except RuntimeError:
        raised = True
    assert raised is True


def test_set_servo_ear_index_bypasses_arbiter():
    arb = _FakeArbiter()
    w = _wrapper(arb)
    cmd = {"cmd": "set_servo", "index": 2, "deg": 45.0}
    assert w.is_head_command(cmd) is False
    assert w.wrap_command(cmd, source="animate") == cmd
    assert arb.calls == []


@pytest.mark.parametrize("command, pose", [
    ({"cmd": "set_servo", "index": 1, "deg": 75.0}, (125.0, 75.0)),
    ({"cmd": "track", "head_tilt": 105.0}, (125.0, 105.0)),
    ({"cmd": "track", "head_pan": 60.0}, (60.0, 80.0)),
])
def test_a_command_for_one_axis_leaves_the_other_where_the_gaze_put_it(command, pose):
    arbiter = HeadControlArbiter({"max_rate_hz": 1000.0})
    arbiter.set_move_callback(lambda pan, tilt: {"ok": True})
    assert arbiter.move(pan=125, tilt=80, source="vlm_interest", priority=50)["ok"]  # not through the transport
    _wrapper(arbiter).wrap_command(command, source="animate")
    assert tuple(arbiter.current_position.values()) == pose


def _bare_service() -> xArduinoSerialService:
    svc = xArduinoSerialService.__new__(xArduinoSerialService)
    svc._logger = __import__("logging").getLogger("test")
    svc._head_arbiter_wrapper = None
    return svc


def test_service_set_head_arbiter_rebuilds_wrapper():
    svc = _bare_service()
    first = _FakeArbiter()
    second = _FakeArbiter()

    svc.set_head_arbiter(first)
    wrapper_first = svc._head_arbiter_wrapper
    assert wrapper_first is not None and wrapper_first.head_arbiter is first

    svc.set_head_arbiter(second)
    assert svc._head_arbiter_wrapper is not wrapper_first
    assert svc._head_arbiter_wrapper.head_arbiter is second
