"""Unit tests for ESP32-S3 web console contract builders."""
from __future__ import annotations

from modules.arduino_serial.contract import (
    build_avoid_cmd,
    build_ir_key_cmd,
    build_menu_goto_cmd,
    build_pid_action_cmd,
    build_sound_both_cmd,
    validate_arduino_payload,
)


def test_new_console_contract_builders_pass_validation():
    avoid = build_avoid_cmd(True)
    assert avoid == {"cmd": "avoid", "enable": True}
    assert validate_arduino_payload(avoid) is None

    ir = build_ir_key_cmd(" up ")
    assert ir == {"cmd": "ir_key", "key": "UP"}
    held = build_ir_key_cmd("up", repeat=True)
    assert held == {"cmd": "ir_key", "key": "UP", "repeat": True}
    assert validate_arduino_payload(held) is None
    assert validate_arduino_payload({"cmd": "ir_key", "key": "UP", "repeat": 1}) is not None
    assert validate_arduino_payload(ir) is None

    menu = build_menu_goto_cmd(" HOME ")
    assert menu == {"cmd": "menu_goto", "menu": "home"}
    assert validate_arduino_payload(menu) is None

    sound = build_sound_both_cmd(False)
    assert sound == {"cmd": "sound", "both": False}
    assert validate_arduino_payload(sound) is None

    pid = build_pid_action_cmd("PID_CLEAR_STALL", id_=1)
    assert pid == {"cmd": "pid_clear_stall", "id": 1}
    assert validate_arduino_payload(pid) is None


def test_invalid_avoid_and_pid_action_fail_validation():
    assert validate_arduino_payload({"cmd": "avoid", "enable": "yes"}) is not None
    assert validate_arduino_payload({"cmd": "pid_unknown", "id": 0}) is not None
