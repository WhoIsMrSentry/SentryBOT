"""The Pi gives the robot the time together with the heartbeat."""

from __future__ import annotations

import logging

from modules.arduino_serial.services.serial_loops import SerialLoopsMixin


class _Service(SerialLoopsMixin):
    def __init__(self, every, fail=False):
        self.cfg = {"clock_sync_s": every}
        self._logger = logging.getLogger("test")
        self.sent = 0
        self.fail = fail

    def sync_clock(self):
        self.sent += 1
        if self.fail:
            raise RuntimeError("no link")


def test_sent_at_once_then_only_when_due():
    svc = _Service(3600)
    due = svc._sync_clock_if_due(100.0, 0.0)
    assert (svc.sent, due) == (1, 3700.0)
    assert svc._sync_clock_if_due(200.0, due) == due and svc.sent == 1
    svc._sync_clock_if_due(3701.0, due)
    assert svc.sent == 2


def test_can_be_switched_off_and_never_breaks_the_heartbeat():
    off = _Service(0)
    off._sync_clock_if_due(100.0, 0.0)
    assert off.sent == 0
    assert _Service(60, fail=True)._sync_clock_if_due(100.0, 0.0) == 160.0
