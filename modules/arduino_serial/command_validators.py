from __future__ import annotations

import math
from typing import Any, Dict, Optional

LIVELINESS_MODES = ("breathe", "idle", "micro")
LIVELINESS_AMPLITUDE_MAX_DEG = 30.0
LIVELINESS_PERIOD_MIN_MS = 200
SERVO_MIN_DEG = 0.0
SERVO_MAX_DEG = 180.0


# Motion bounds: mirror arduino/firmware/xMain/xConfig.h (SKATE_SPEED_LIMIT, STEPPER_MAX_SPEED,
# STEPPER_MAX_MOVE_STEPS, STEPPER_MAX_POS_STEPS, DRIVE_TTL_MIN_MS, DRIVE_TTL_MAX_MS).
DRIVE_MAX_VALUE = 2000
DRIVE_TTL_MIN_MS = 100
DRIVE_TTL_MAX_MS = 5000
STEPPER_MAX_SPEED = 2000
MOVE_MAX_STEPS = 20000
STEPPER_MAX_POS_STEPS = 1_000_000


# User settings of the ESP (arduino/firmware/xMain/app/xSettings.h): key -> (min, max).
SETTINGS_BOUNDS: dict[str, tuple[float, float]] = {
    "home": (0, 2),
    "backlight": (0, 1),
    "toast": (2, 10),
    "speed": (100, 2000),
    "accel": (200, 4000),
    "avoid": (0, 1),
    "avoidCm": (10, 80),
    "servo": (10, 240),
    "live": (0, 2),
    "panMin": (0, 90),
    "panMax": (90, 180),
    "tiltMin": (0, 90),
    "tiltMax": (90, 180),
    "chem": (0, 2),
    "cells": (0, 8),
    "mah": (0, 20000),
    "fanMode": (0, 1),
    "fan": (0, 100),
    "out": (0, 3),
    "freq": (200, 4000),
    "beep": (0, 1),
    "laserOff": (0, 120),
    "led": (0, 255),
    "ntp": (0, 1),
    "fav": (0, 3),
    "kp": (0, 5),
    "ki": (0, 2),
    "kd": (0, 2),
}


# Numbers must be JSON numbers: the firmware's strtol/strtod parser reads "12" (a string) as missing
# and silently falls back to its default, so strings are rejected here instead of being "accepted".
def _as_int(value: Any) -> Optional[int]:
    if isinstance(value, (bool, str, bytes)):
        return None
    if isinstance(value, float) and (not math.isfinite(value) or not value.is_integer()):
        return None
    try:
        return int(value)
    except Exception:
        return None


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, (bool, str, bytes)):
        return None
    try:
        parsed = float(value)
    except Exception:
        return None
    if not math.isfinite(parsed):
        return None
    return parsed


def _is_bool(value: Any) -> bool:
    return isinstance(value, bool)


def _validate_settings_set(payload: Dict[str, Any]) -> Optional[str]:
    values = payload.get("set")
    if not isinstance(values, dict) or not values:
        return "settings_set requires a non-empty object 'set'"
    for key, raw in values.items():
        bounds = SETTINGS_BOUNDS.get(key)
        if bounds is None:
            return f"settings_set: unknown setting '{key}'"
        value = _as_float(raw)
        if value is None or not bounds[0] <= value <= bounds[1]:
            return f"settings_set '{key}' must be a number in [{bounds[0]},{bounds[1]}]"
    return None


def _validate_track(payload: Dict[str, Any]) -> Optional[str]:
    has_head = any(k in payload for k in ("head_tilt", "head_pan", "tilt", "pan"))
    if not has_head and "drive" not in payload:
        return "track requires head keys and/or 'drive'"
    for key in ("head_tilt", "head_pan", "tilt", "pan", "drive"):
        if key in payload and _as_float(payload.get(key)) is None:
            return f"track '{key}' must be numeric"
    return None


VALID_MENU_TARGETS: frozenset[str] = frozenset({
    "home", "main", "motion", "drive", "motor", "pid", "encoder",
    "servo", "head", "poses", "limits",
    "sensors", "ultra", "imu", "temps", "rfid", "extra",
    "power_menu", "power", "currents", "voltage", "rails", "fuses", "battery_profile",
    "sound", "songs", "expressions", "laser",
    "network", "wifi", "pi", "address",
    "settings", "probe_names",
    "diagnostics", "alerts", "system", "i2c", "test", "calibrate", "stats",
})
# Clock of the Pi: 2025-01-01 (firmware Clock::VALID_FROM) to the last 32-bit second.
TIME_SET_MIN_EPOCH = 1735689600
TIME_SET_MAX_EPOCH = 2**31 - 1
# Menu actions without a command of their own (firmware app/xMenuBridge.h menuActFrom).
VALID_MENU_ACTS: frozenset[str] = frozenset({
    "pi_power", "laser", "head_preset", "head_save", "clear_stall", "cal_encoder", "cal_imu", "cal_current", "cal_cancel",
    "setup_ap", "clear_alarms", "factory", "reboot", "learn", "learn_cancel",
    "probe_name", "test",
})

# Power board (PDB) contract: mirrors arduino/firmware/xMain/app/xPowerTypes.h + xConfig.h
POWER_RAILS: frozenset[str] = frozenset({"motor", "pi"})
POWER_CAL_RAILS: frozenset[str] = frozenset({"motor", "pi", "5v"})
POWER_PI_OFF_MIN_MS = 1000
POWER_PI_OFF_MAX_MS = 120000
POWER_SOURCES: tuple[str, ...] = ("unknown", "adapter", "battery", "dc")
POWER_SOURCE_BASES: tuple[str, ...] = ("none", "forced", "hp_id", "window", "evidence", "prior")
POWER_POLICY_STATES: tuple[str, ...] = ("normal", "warn", "motor_cut", "shutdown", "pi_off")
POWER_BATTERY_CHEMISTRIES: tuple[str, ...] = ("none", "liion", "lifepo4", "leadacid")
# Hardware faults: PCF8574 P7 (head) / P3 (Pi) / P2 (VMOT) sense, ADS1115 presence, missing battery profile
POWER_FAULTS: tuple[str, ...] = (
    "fuse_head_blown", "fuse_pi_blown", "fuse_motor_blown", "motor_switch_stuck",
    "ads_missing", "battery_profile_missing",
)
POWER_EVENTS: frozenset[str] = frozenset({
    "power_source", "power_warn", "power_motor_cut", "power_shutdown", "power_pi_off",
    "power_pi_cycle", "power_zero", "power_zero_rejected", "power_fault_cleared", *POWER_FAULTS,
})
# Ana Kart spare 3.3 V I2C sockets (presence only, reported by the i2c_scan command / boot log)
I2C_SPARE_SENSORS: dict[str, tuple[int, ...]] = {
    "vl53l0x": (0x29,), "bme280": (0x76, 0x77), "bmp280": (0x76, 0x77), "bme680": (0x76, 0x77),
    "qmc5883l": (0x0D,),
}
POWER_TELEMETRY_KEYS: tuple[str, ...] = (
    "valid", "src", "basis", "v_in", "i_in", "p_in", "i_pi", "i_5v", "i_motor", "r_est",
    "soc_valid", "soc", "soc_v", "remaining_mah", "tte_min", "policy", "adapter_w",
    "batt", "rails", "pi_off_in_ms", "zero_mv", "fan", "sense", "faults", "conv_c", "hw",
)


def _validate_drive(payload: Dict[str, Any]) -> Optional[str]:
    value = _as_float(payload.get("value"))
    if value is None:
        return "drive requires numeric 'value'"
    if abs(value) > DRIVE_MAX_VALUE:
        return f"drive 'value' must be in [-{DRIVE_MAX_VALUE},{DRIVE_MAX_VALUE}] (0 = stop)"
    if "turn" in payload:
        turn = _as_int(payload.get("turn"))
        if turn is None or abs(turn) > DRIVE_MAX_VALUE:
            return f"drive 'turn' must be an integer in [-{DRIVE_MAX_VALUE},{DRIVE_MAX_VALUE}] (+ = right)"
    if "ttl_ms" in payload:
        ttl = _as_int(payload.get("ttl_ms"))
        if ttl is None or not DRIVE_TTL_MIN_MS <= ttl <= DRIVE_TTL_MAX_MS:
            return f"drive 'ttl_ms' must be an integer in [{DRIVE_TTL_MIN_MS},{DRIVE_TTL_MAX_MS}]"
    if "sit" in payload and not _is_bool(payload.get("sit")):
        return "drive 'sit' must be boolean"
    return None


def _validate_move(payload: Dict[str, Any]) -> Optional[str]:
    if "left" not in payload and "right" not in payload:
        return "move requires 'left' and/or 'right' (relative steps)"
    for key in ("left", "right"):
        if key in payload:
            steps = _as_int(payload.get(key))
            if steps is None or abs(steps) > MOVE_MAX_STEPS:
                return f"move '{key}' must be an integer in [-{MOVE_MAX_STEPS},{MOVE_MAX_STEPS}]"
    if "speed" in payload:
        speed = _as_float(payload.get("speed"))
        if speed is None or not 0 < speed <= STEPPER_MAX_SPEED:
            return f"move 'speed' must be in (0,{STEPPER_MAX_SPEED}] steps/s"
    if "sit" in payload and not _is_bool(payload.get("sit")):
        return "move 'sit' must be boolean"
    return None


def _validate_liveliness(payload: Dict[str, Any]) -> Optional[str]:
    if "enable" not in payload or not _is_bool(payload.get("enable")):
        return "liveliness requires boolean 'enable'"
    if not payload.get("enable"):
        return None
    if "mode" in payload and payload.get("mode") not in LIVELINESS_MODES:
        return f"liveliness 'mode' must be one of {LIVELINESS_MODES}"
    if "amplitude_deg" in payload:
        amp = _as_float(payload.get("amplitude_deg"))
        if amp is None or amp < 0 or amp > LIVELINESS_AMPLITUDE_MAX_DEG:
            return f"liveliness 'amplitude_deg' must be in [0,{int(LIVELINESS_AMPLITUDE_MAX_DEG)}]"
    if "period_ms" in payload:
        period = _as_int(payload.get("period_ms"))
        if period is None or period < LIVELINESS_PERIOD_MIN_MS:
            return f"liveliness 'period_ms' must be >= {LIVELINESS_PERIOD_MIN_MS}"
    for key in ("pan_center", "tilt_center"):
        if key in payload:
            val = _as_float(payload.get(key))
            if val is None or val < SERVO_MIN_DEG or val > SERVO_MAX_DEG:
                return f"liveliness '{key}' must be in [{int(SERVO_MIN_DEG)},{int(SERVO_MAX_DEG)}]"
    return None


def _validate_encoder_calibrate(payload: Dict[str, Any]) -> Optional[str]:
    if "duration_ms" in payload:
        dur = _as_int(payload.get("duration_ms"))
        if dur is None or dur <= 0:
            return "encoder_calibrate 'duration_ms' must be > 0"
    return None


def _validate_telemetry_start(payload: Dict[str, Any]) -> Optional[str]:
    if "interval_ms" in payload:
        interval = _as_int(payload.get("interval_ms"))
        if interval is None or interval <= 0:
            return "telemetry_start 'interval_ms' must be > 0"
    return None


def _validate_laser(payload: Dict[str, Any]) -> Optional[str]:
    if "on" not in payload or not _is_bool(payload.get("on")):
        return "laser requires boolean 'on'"
    if payload.get("on"):
        if payload.get("both") is True:
            return None
        lid = _as_int(payload.get("id"))
        if lid not in (1, 2):
            return "laser requires 'id' as 1 or 2 when 'on' is true and both is not true"
    return None


def _validate_sound(payload: Dict[str, Any]) -> Optional[str]:
    if "out" in payload and payload.get("out") not in ("loud", "quiet"):
        return "sound 'out' must be 'loud' or 'quiet'"
    if "mode" in payload and payload.get("mode") not in ("loud", "quiet"):
        return "sound 'mode' must be 'loud' or 'quiet'"
    if "both" in payload and not _is_bool(payload.get("both")):
        return "sound 'both' must be boolean"
    if "out" not in payload and "mode" not in payload and "both" not in payload:
        return "sound requires one of: out, mode, both"
    return None


def _validate_buzzer(payload: Dict[str, Any]) -> Optional[str]:
    freq = _as_int(payload.get("freq", 2200))
    ms = _as_int(payload.get("ms", 60))
    if freq is None:
        return "buzzer 'freq' must be integer"
    if ms is None:
        return "buzzer 'ms' must be integer"
    if "out" in payload and payload.get("out") not in ("loud", "quiet"):
        return "buzzer 'out' must be 'loud' or 'quiet'"
    return None


def _validate_sound_play(payload: Dict[str, Any]) -> Optional[str]:
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip():
        return "sound_play requires non-empty 'name'"
    if "out" in payload and payload.get("out") not in ("loud", "quiet"):
        return "sound_play 'out' must be 'loud' or 'quiet'"
    return None


def _validate_speech(payload: Dict[str, Any]) -> Optional[str]:
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        return "speech requires non-empty 'text'"
    return None


def _validate_cute(payload: Dict[str, Any]) -> Optional[str]:
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip():
        return "cute requires non-empty 'name'"
    return None


def _validate_lcd(payload: Dict[str, Any]) -> Optional[str]:
    if "overlay" in payload and not _is_bool(payload.get("overlay")):
        return "lcd 'overlay' must be boolean"
    if "restore" in payload and not _is_bool(payload.get("restore")):
        return "lcd 'restore' must be boolean"
    if "id" in payload and _as_int(payload.get("id")) is None:
        return "lcd 'id' must be integer"
    text_keys = ("msg", "top", "bottom", "l1", "l2", "l3", "l4")
    for k in text_keys:
        if k in payload and payload.get(k) is not None and not isinstance(payload.get(k), str):
            return f"lcd '{k}' must be string"
    if payload.get("restore") is True:
        return None
    has_msg = any(isinstance(payload.get(k), str) and payload.get(k).strip() for k in text_keys)
    if not has_msg:
        return "lcd requires non-empty 'msg', 'top'/'bottom', or 'l1'..'l4'"
    return None


def _validate_avoid(payload: Dict[str, Any]) -> Optional[str]:
    if "enable" not in payload or not _is_bool(payload.get("enable")):
        return "avoid requires boolean 'enable'"
    return None


def _validate_ir_key(payload: Dict[str, Any]) -> Optional[str]:
    if "key" not in payload:
        return "ir_key requires 'key'"
    if not isinstance(payload.get("repeat", False), bool):
        return "ir_key 'repeat' must be boolean"
    return None


def _validate_time_set(payload: Dict[str, Any]) -> Optional[str]:
    epoch = payload.get("epoch")
    if isinstance(epoch, bool) or not isinstance(epoch, int) or not TIME_SET_MIN_EPOCH <= epoch <= TIME_SET_MAX_EPOCH:
        return f"time_set 'epoch' must be UTC seconds in {TIME_SET_MIN_EPOCH}..{TIME_SET_MAX_EPOCH}"
    return None


def _validate_menu_act(payload: Dict[str, Any]) -> Optional[str]:
    if payload.get("act") not in VALID_MENU_ACTS:
        return f"menu_act 'act' must be one of {sorted(VALID_MENU_ACTS)}"
    for name in ("a", "b"):
        value = payload.get(name, 0)
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 255:
            return f"menu_act '{name}' must be an integer 0..255"
    return None


def _validate_menu_goto(payload: Dict[str, Any]) -> Optional[str]:
    menu = payload.get("menu")
    if not isinstance(menu, str) or not menu.strip():
        return "menu_goto requires 'menu'"
    norm = menu.strip().lower()
    if norm not in VALID_MENU_TARGETS:
        return f"menu_goto 'menu' must be one of {sorted(VALID_MENU_TARGETS)}"
    return None


def _validate_temp_read(payload: Dict[str, Any]) -> Optional[str]:
    return None


def _validate_power_rail(payload: Dict[str, Any]) -> Optional[str]:
    rail = payload.get("rail")
    if rail not in POWER_RAILS:
        return f"power_rail 'rail' must be one of {sorted(POWER_RAILS)}"
    if not _is_bool(payload.get("on")):
        return "power_rail requires boolean 'on'"
    if rail == "pi" and payload.get("on") is False:
        return "power_rail cannot cut the Pi rail directly; use power_pi_off"
    return None


def _validate_power_pi_off(payload: Dict[str, Any]) -> Optional[str]:
    if "delay_ms" not in payload:
        return None
    delay = _as_int(payload.get("delay_ms"))
    if delay is None or not POWER_PI_OFF_MIN_MS <= delay <= POWER_PI_OFF_MAX_MS:
        return f"power_pi_off 'delay_ms' must be in [{POWER_PI_OFF_MIN_MS},{POWER_PI_OFF_MAX_MS}]"
    return None


def _validate_power_cal(payload: Dict[str, Any]) -> Optional[str]:
    if "rail" in payload and payload.get("rail") not in POWER_CAL_RAILS:
        return f"power_cal 'rail' must be one of {sorted(POWER_CAL_RAILS)}"
    return None


def _validate_fan(payload: Dict[str, Any]) -> Optional[str]:
    has_auto, has_duty = "auto" in payload, "duty" in payload
    if has_auto == has_duty:
        return "fan requires exactly one of 'auto' or 'duty'"
    if has_auto:
        return None if payload.get("auto") is True else "fan 'auto' must be true"
    duty = _as_int(payload.get("duty"))
    if duty is None or not 0 <= duty <= 100:
        return "fan 'duty' must be an integer in [0,100]"
    return None


def _check_enum(power: Dict[str, Any], key: str, allowed: tuple[str, ...]) -> Optional[str]:
    if power.get(key) not in allowed:
        return f"power '{key}' must be one of {allowed}"
    return None


def validate_power_telemetry(power: Any) -> Optional[str]:
    """Validate the firmware `power` object (power_status reply and HTTP /state)."""
    if not isinstance(power, dict):
        return "power telemetry must be an object"
    missing = [k for k in POWER_TELEMETRY_KEYS if k not in power]
    if missing:
        return f"power telemetry missing keys: {missing}"
    for key, allowed in (("src", POWER_SOURCES), ("basis", POWER_SOURCE_BASES), ("policy", POWER_POLICY_STATES)):
        err = _check_enum(power, key, allowed)
        if err:
            return err
    soc = power.get("soc")
    if power.get("soc_valid") is True and (_as_float(soc) is None or not 0.0 <= float(soc) <= 100.0):
        return "power 'soc' must be in [0,100] when soc_valid"
    batt = power.get("batt")
    if not isinstance(batt, dict) or batt.get("chem") not in POWER_BATTERY_CHEMISTRIES:
        return f"power 'batt.chem' must be one of {POWER_BATTERY_CHEMISTRIES}"
    rails = power.get("rails")
    if not isinstance(rails, dict) or not all(_is_bool(rails.get(r)) for r in sorted(POWER_RAILS)):
        return "power 'rails' must hold boolean 'motor' and 'pi'"
    faults = power.get("faults")
    if not isinstance(faults, dict) or not all(_is_bool(faults.get(f)) for f in POWER_FAULTS):
        return f"power 'faults' must hold booleans {list(POWER_FAULTS)}"
    return None


def active_power_faults(power: Any) -> list[str]:
    """Names of the hardware faults currently flagged in a firmware `power` object."""
    faults = power.get("faults") if isinstance(power, dict) else None
    if not isinstance(faults, dict):
        return []
    return [name for name in POWER_FAULTS if faults.get(name) is True]


def validate_power_event(msg: Any) -> Optional[str]:
    """Validate an ESP32-S3 power event line (power_*, fuse_*, motor_rail_missing)."""
    if not isinstance(msg, dict):
        return "power event must be an object"
    event = msg.get("event")
    if event not in POWER_EVENTS:
        return f"unknown power event {event!r}"
    if event == "power_fault_cleared" and msg.get("fault") not in POWER_FAULTS:
        return f"power_fault_cleared 'fault' must be one of {POWER_FAULTS}"
    return None


def _validate_status_led(payload: Dict[str, Any]) -> Optional[str]:
    if "mode" in payload:
        mode = payload.get("mode")
        if not isinstance(mode, str) or mode.strip().lower() not in ("test", "status", "auto"):
            return "status_led 'mode' must be one of ('test', 'status', 'auto')"
    if "brightness" in payload:
        bri = _as_int(payload.get("brightness"))
        if bri is None or bri < 0 or bri > 255:
            return "status_led 'brightness' must be an integer in [0,255]"
    if "ms" in payload:
        dur = _as_int(payload.get("ms"))
        if dur is None or dur <= 0:
            return "status_led 'ms' must be > 0"
    return None
