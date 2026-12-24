"""What the robot asked of its board last; the board itself does not report these things."""
from __future__ import annotations

import pytest

from modules.arduino_serial.contract import build_avoid_cmd, build_drive_cmd, build_fan_cmd, build_liveliness_cmd, build_track_cmd
from modules.arduino_serial.services.last_orders import LastOrders
from modules.arduino_serial.xArduinoSerialService import xArduinoSerialService

NOW = 1_800_000_000.0
QUIET = {"pan": None, "tilt": None, "drive": 0.0, "turn": 0.0, "lasers": [False, False], "fan": None, "lcd": None,
         "avoid": None, "liveliness": None}


def _after(*payloads, later=0.0):
    orders = LastOrders()
    for payload in payloads:
        orders.note(payload, NOW)
    return orders.now(NOW + later)


def test_nothing_was_asked_yet():
    assert LastOrders().now(NOW) == QUIET


@pytest.mark.parametrize(("payload", "pan", "tilt"), [
    (build_track_cmd(head_pan=70, head_tilt=95), 70.0, 95.0),
    ({"cmd": "set_servo", "index": 0, "deg": 60}, 60.0, None),
    ({"cmd": "set_servo", "index": 1, "deg": 100}, None, 100.0),
    ({"cmd": "set_pose", "pose": [80, 85, 90]}, 80.0, 85.0),
])
def test_where_the_head_was_sent(payload, pan, tilt):
    at = _after(payload)
    assert (at["pan"], at["tilt"]) == (pan, tilt)


def test_the_wheels_stop_by_themselves_when_nobody_holds_the_button():
    held = build_drive_cmd(600, turn=-200, ttl_ms=500)
    assert (_after(held, later=0.4)["drive"], _after(held, later=0.4)["turn"]) == (600.0, -200.0)
    assert _after(held, later=0.6)["drive"] == 0.0
    assert _after(build_drive_cmd(600), later=60)["drive"] == 600.0  # no limit was given


@pytest.mark.parametrize("stop", [build_drive_cmd(0), {"cmd": "estop"}, {"cmd": "home"}, {"cmd": "stand"}])
def test_what_stops_the_wheels(stop):
    assert _after(build_drive_cmd(600), stop)["drive"] == 0.0


def test_lasers():
    assert _after({"cmd": "laser", "on": True, "both": True})["lasers"] == [True, True]
    assert _after({"cmd": "laser", "on": True, "id": 2})["lasers"] == [False, True]
    assert _after({"cmd": "laser", "on": True, "both": True}, {"cmd": "estop"})["lasers"] == [False, False]
    assert _after({"cmd": "laser", "on": True, "both": True}, {"cmd": "laser", "on": False})["lasers"] == [False, False]


def test_the_fan():
    assert _after(build_fan_cmd(duty=50))["fan"] == "50"
    assert _after(build_fan_cmd(duty=50), build_fan_cmd(auto=True))["fan"] == "auto"


def test_the_switches_are_unknown_until_somebody_says_them():
    now = _after(build_avoid_cmd(False), build_liveliness_cmd(enable=True, mode="breathe"))
    assert (now["avoid"], now["liveliness"]) == (False, True)
    orders = LastOrders()
    orders.learn({"ok": True, "avoid_enable": True})  # changed in the menu of the robot
    orders.learn({"ok": False, "error": "timeout"})
    assert orders.now(NOW)["avoid"] is True and orders.now(NOW)["liveliness"] is None


def test_the_display_shows_plain_letters_in_the_middle_for_a_while():
    hello = {"cmd": "lcd", "l1": "Merhaba dünya", "l2": "nasılsın"}
    assert _after(hello)["lcd"] == ["   Merhaba dunya", "      nasilsin", "", ""]
    assert _after(hello, later=16)["lcd"] is None  # the board is back at its own menu
    assert _after(hello, {"cmd": "lcd", "restore": True})["lcd"] is None


def test_other_ways_to_write_on_the_display():
    assert _after({"cmd": "lcd", "top": "Saat", "bottom": "12:30"})["lcd"] == ["", "        Saat", "       12:30", ""]
    long = _after({"cmd": "lcd", "msg": "Bu satır yirmi harften uzun olduğu için bölünür"})["lcd"]
    assert [row.strip() for row in long] == ["Bu satir yirmi", "harften uzun oldugu", "icin bolunur", ""]


def test_the_service_notes_what_it_sends():
    service = xArduinoSerialService(
        config_overrides={"transport": "esp_http", "esp_base_url": "http://127.0.0.1:9", "auto_heartbeat": False},
        head_arbiter_enabled=False,
    )
    service._esp_http = type("Board", (), {"post": staticmethod(lambda *_a, **_k: (_ for _ in ()).throw(OSError("no board")))})()
    try:
        service.send(build_track_cmd(head_pan=70, head_tilt=95))
    except Exception:
        pass
    assert service.last_orders.now()["pan"] == 70.0  # without a board the page still shows what was wanted
