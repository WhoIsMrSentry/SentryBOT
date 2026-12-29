from __future__ import annotations

from typing import Any, Dict, Optional

from .contract_validators import (  # noqa: F401
    SERVO_INDEX_PAN,
    SERVO_INDEX_TILT,
    SERVO_INDEX_EAR_L,
    SERVO_INDEX_EAR_R,
    SERVO_COUNT,
    SERVO_MIN_DEG,
    SERVO_MAX_DEG,
    SERVO_BOUNDS,
    LIVELINESS_MODES,
    LIVELINESS_AMPLITUDE_MAX_DEG,
    LIVELINESS_PERIOD_MIN_MS,
    SIMPLE_CMDS,
    PID_ACTION_CMDS,
    _as_int,
    _as_float,
    _is_bool,
    _validate_pose_values,
    _validate_stepper_id,
    _validate_ack_seq,
    _validate_set_servo,
    _validate_set_pose,
    _validate_stepper,
    _validate_zero_set,
    _validate_stepper_cfg,
    _validate_pid_enable,
    _validate_pid_set,
    _validate_pid_action,
    _validate_policy,
    _validate_tune,
    _validate_track,
    _validate_drive,
    _validate_move,
    _validate_liveliness,
    _validate_encoder_calibrate,
    _validate_telemetry_start,
    _validate_laser,
    _validate_sound,
    _validate_buzzer,
    _validate_sound_play,
    _validate_speech,
    _validate_cute,
    _validate_lcd,
    _validate_avoid,
    _validate_ir_key,
    _validate_menu_goto,
    _validate_temp_read,
    _validate_status_led,
    _validate_power_rail,
    _validate_power_pi_off,
    _validate_power_cal,
    _validate_fan,
    _VALIDATORS,
    validate_arduino_payload,
    validate_liveliness_cmd,
)
from .command_validators import (  # noqa: F401
    POWER_RAILS,
    POWER_CAL_RAILS,
    POWER_PI_OFF_MIN_MS,
    POWER_PI_OFF_MAX_MS,
    POWER_SOURCES,
    POWER_SOURCE_BASES,
    POWER_POLICY_STATES,
    POWER_BATTERY_CHEMISTRIES,
    POWER_EVENTS,
    POWER_FAULTS,
    DRIVE_MAX_VALUE,
    DRIVE_TTL_MAX_MS,
    DRIVE_TTL_MIN_MS,
    SETTINGS_BOUNDS,
    STEPPER_MAX_SPEED,
    MOVE_MAX_STEPS,
    STEPPER_MAX_POS_STEPS,
    POWER_TELEMETRY_KEYS,
    I2C_SPARE_SENSORS,
    active_power_faults,
    validate_power_event,
    validate_power_telemetry,
)


def build_ack_cmd(ack_seq: int, ok: bool = True) -> Dict[str, Any]:
    return {"ok": bool(ok), "ack_seq": int(ack_seq)}


def build_telemetry_start_cmd(interval_ms: int) -> Dict[str, Any]:
    return {"cmd": "telemetry_start", "interval_ms": int(interval_ms)}


def build_set_servo_cmd(index: int, deg: float) -> Dict[str, Any]:
    return {"cmd": "set_servo", "index": int(index), "deg": float(deg)}


def build_simple_cmd(cmd: str) -> Dict[str, Any]:
    return {"cmd": str(cmd)}


def build_set_pose_cmd(pose: Any, duration_ms: Optional[int] = None) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "set_pose", "pose": list(pose)}
    if duration_ms is not None:
        payload["duration_ms"] = int(duration_ms)
    return payload


def build_stepper_cmd(id_: int, mode: str, value: Any, drive: Optional[Any] = None) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "stepper", "id": int(id_), "mode": str(mode), "value": value}
    if drive is not None:
        payload["drive"] = drive
    return payload


def build_stepper_cfg_cmd(max_speed: Optional[Any] = None, accel: Optional[Any] = None) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "stepper_cfg"}
    if max_speed is not None:
        payload["maxSpeed"] = max_speed
    if accel is not None:
        payload["accel"] = accel
    return payload


def build_zero_set_cmd(p1: int, p2: int) -> Dict[str, Any]:
    return {"cmd": "zero_set", "p1": int(p1), "p2": int(p2)}


def build_pid_enable_cmd(id_: int, enable: bool) -> Dict[str, Any]:
    return {"cmd": "pid_enable", "id": int(id_), "enable": bool(enable)}


def build_pid_set_cmd(
    id_: int,
    *,
    target: Optional[float] = None,
    kp: Optional[float] = None,
    ki: Optional[float] = None,
    kd: Optional[float] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "pid_set", "id": int(id_)}
    if target is not None:
        payload["target"] = float(target)
    if kp is not None:
        payload["kp"] = float(kp)
    if ki is not None:
        payload["ki"] = float(ki)
    if kd is not None:
        payload["kd"] = float(kd)
    return payload


def build_pid_status_cmd(id_: int) -> Dict[str, Any]:
    return {"cmd": "pid_status", "id": int(id_)}


def build_tune_cmd(
    pid: Optional[Dict[str, Any]] = None,
    skate: Optional[Dict[str, Any]] = None,
    servo_speed: Optional[Any] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "tune"}
    if pid is not None:
        payload["pid"] = pid
    if skate is not None:
        payload["skate"] = skate
    if servo_speed is not None:
        payload["servo_speed"] = servo_speed
    return payload


def build_policy_cmd(pose: Optional[Any] = None, steppers: Optional[Any] = None) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "policy"}
    if pose is not None:
        payload["pose"] = list(pose)
    if steppers is not None:
        payload["steppers"] = list(steppers)
    return payload


def build_track_cmd(
    head_tilt: Optional[Any] = None,
    head_pan: Optional[Any] = None,
    drive: Optional[Any] = None,
    tilt: Optional[Any] = None,
    pan: Optional[Any] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "track"}
    if head_tilt is not None:
        payload["head_tilt"] = head_tilt
    if head_pan is not None:
        payload["head_pan"] = head_pan
    if tilt is not None:
        payload["tilt"] = tilt
    if pan is not None:
        payload["pan"] = pan
    if drive is not None:
        payload["drive"] = drive
    return payload


def drive_ttl_ms(duration_s: float) -> int:
    """Dead-man time for a drive that should last duration_s, inside what the firmware accepts."""
    return int(max(DRIVE_TTL_MIN_MS, min(DRIVE_TTL_MAX_MS, float(duration_s) * 1000.0)))


def build_drive_cmd(
    value: Any,
    sit: Optional[bool] = None,
    turn: Optional[int] = None,
    ttl_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Skate drive speed (steps/s). 0 = ramped stop (never latches); needs sit mode or sit=True.

    turn: steps/s added to the left and taken from the right wheel (+ = right).
    ttl_ms: dead-man; the wheels stop unless the command is repeated within this time.
    """
    payload: Dict[str, Any] = {"cmd": "drive", "value": value}
    if turn is not None:
        payload["turn"] = int(turn)
    if ttl_ms is not None:
        payload["ttl_ms"] = int(ttl_ms)
    if sit is not None:
        payload["sit"] = bool(sit)
    return payload


def build_move_cmd(
    left: Optional[int] = None,
    right: Optional[int] = None,
    speed: Optional[float] = None,
    sit: Optional[bool] = None,
) -> Dict[str, Any]:
    """Relative wheel move in steps (repeats add up). Cancels skate drive so nothing overrides it."""
    payload: Dict[str, Any] = {"cmd": "move"}
    if left is not None:
        payload["left"] = int(left)
    if right is not None:
        payload["right"] = int(right)
    if speed is not None:
        payload["speed"] = float(speed)
    if sit is not None:
        payload["sit"] = bool(sit)
    return payload


def build_turn_cmd(steps: int, speed: Optional[float] = None, sit: Optional[bool] = None) -> Dict[str, Any]:
    """Turn in place: positive steps = right (left wheel forward, right wheel back)."""
    return build_move_cmd(left=int(steps), right=-int(steps), speed=speed, sit=sit)


def build_liveliness_cmd(
    enable: bool,
    mode: str = "breathe",
    amplitude_deg: Optional[float] = None,
    period_ms: Optional[int] = None,
    pan_center: Optional[float] = None,
    tilt_center: Optional[float] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "liveliness", "enable": bool(enable)}
    if mode is not None:
        payload["mode"] = str(mode)
    if amplitude_deg is not None:
        payload["amplitude_deg"] = float(amplitude_deg)
    if period_ms is not None:
        payload["period_ms"] = int(period_ms)
    if pan_center is not None:
        payload["pan_center"] = float(pan_center)
    if tilt_center is not None:
        payload["tilt_center"] = float(tilt_center)
    return payload


def build_laser_cmd(on: bool, id_: Optional[int] = None, both: Optional[bool] = None) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "laser", "on": bool(on)}
    if id_ is not None:
        payload["id"] = int(id_)
    if both is not None:
        payload["both"] = bool(both)
    return payload


def build_cute_cmd(name: str) -> Dict[str, Any]:
    return {"cmd": "cute", "name": str(name)}


def build_sound_output_cmd(mode: str) -> Dict[str, Any]:
    return {"cmd": "sound", "out": str(mode).strip().lower()}


def build_buzzer_cmd(freq: Any = 2200, ms: Any = 60, out: Optional[str] = None) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "buzzer", "freq": int(freq), "ms": int(ms)}
    if out is not None:
        payload["out"] = str(out).strip().lower()
    return payload


def build_sound_play_cmd(name: str, out: Optional[str] = None) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"cmd": "sound_play", "name": str(name)}
    if out is not None:
        payload["out"] = str(out).strip().lower()
    return payload


def build_lcd_cmd(
    id_: Optional[int] = None,
    msg: Optional[str] = None,
    top: Optional[str] = None,
    bottom: Optional[str] = None,
    *,
    l1: Optional[str] = None,
    l2: Optional[str] = None,
    l3: Optional[str] = None,
    l4: Optional[str] = None,
    overlay: Optional[bool] = None,
    restore: Optional[bool] = None,
) -> Dict[str, Any]:
    """Build an Arduino LCD payload supporting legacy 2-line, 20x4 multi-line, overlay, and restore modes."""
    payload: Dict[str, Any] = {"cmd": "lcd"}
    if id_ is not None:
        payload["id"] = int(id_)
    if msg is not None:
        payload["msg"] = str(msg)
    if top is not None:
        payload["top"] = str(top)
    if bottom is not None:
        payload["bottom"] = str(bottom)
    for key, val in (("l1", l1), ("l2", l2), ("l3", l3), ("l4", l4)):
        if val is not None:
            payload[key] = str(val)
    if overlay is not None:
        payload["overlay"] = bool(overlay)
    if restore is not None:
        payload["restore"] = bool(restore)
    return payload


def build_status_led_cmd(
    *,
    mode: Optional[str] = None,
    brightness: Optional[int] = None,
    ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Build a status_led command controlling ESP32-S3 GPIO 48 onboard NeoPixel."""
    payload: Dict[str, Any] = {"cmd": "status_led"}
    if mode is not None:
        payload["mode"] = str(mode).strip().lower()
    if brightness is not None:
        payload["brightness"] = int(brightness)
    if ms is not None:
        payload["ms"] = int(ms)
    return payload


def build_avoid_cmd(enable: bool) -> Dict[str, Any]:
    """Build ultrasonic obstacle avoidance toggle command."""
    return {"cmd": "avoid", "enable": bool(enable)}


def build_ir_key_cmd(key: str, repeat: bool = False) -> Dict[str, Any]:
    """Build a remote-control key press for the LCD menu (repeat = the key is still held)."""
    payload: Dict[str, Any] = {"cmd": "ir_key", "key": str(key).strip().upper()}
    if repeat:
        payload["repeat"] = True
    return payload


def build_time_set_cmd(epoch: float) -> Dict[str, Any]:
    """Give the robot the time (UTC seconds). It has no battery clock and may have no internet."""
    return {"cmd": "time_set", "epoch": int(epoch)}


def build_menu_act_cmd(act: str, a: int = 0, b: int = 0) -> Dict[str, Any]:
    """Build a menu action (VALID_MENU_ACTS): Pi power, calibration, probe names, hardware test, reboot..."""
    return {"cmd": "menu_act", "act": str(act).strip().lower(), "a": int(a), "b": int(b)}


def build_menu_goto_cmd(menu: str) -> Dict[str, Any]:
    """Build direct virtual LCD menu navigation command."""
    return {"cmd": "menu_goto", "menu": str(menu).strip().lower()}


def build_sound_both_cmd(enable: bool) -> Dict[str, Any]:
    """Build dual buzzer output enable/disable command."""
    return {"cmd": "sound", "both": bool(enable)}


def build_pid_action_cmd(action: str, id_: int = 0) -> Dict[str, Any]:
    """Build stepper PID maintenance command (pid_clear_stall, pid_status, pid_reset)."""
    return {"cmd": str(action).strip().lower(), "id": int(id_)}


def build_speech_cmd(text: str) -> Dict[str, Any]:
    """Build onboard Morse buzzer speech command for ESP32-S3."""
    return {"cmd": "speech", "text": str(text)}


def build_encoder_calibrate_cmd(duration_ms: Optional[int] = None) -> Dict[str, Any]:
    """Build Hall encoder PPR calibration command for ESP32-S3."""
    payload: Dict[str, Any] = {"cmd": "encoder_calibrate"}
    if duration_ms is not None:
        payload["duration_ms"] = int(duration_ms)
    return payload


def build_power_status_cmd() -> Dict[str, Any]:
    """Build the power board telemetry request (input V/I/W, rail currents, source, SoC)."""
    return {"cmd": "power_status"}


def build_power_rail_cmd(rail: str, on: bool) -> Dict[str, Any]:
    """Build a PDB rail switch command (motor on/off, Pi on; Pi off goes through power_pi_off)."""
    return {"cmd": "power_rail", "rail": str(rail).strip().lower(), "on": bool(on)}


def build_power_pi_off_cmd(delay_ms: Optional[int] = None) -> Dict[str, Any]:
    """Build a delayed Pi 5.1 V rail cut (sent by the Pi right before it halts)."""
    payload: Dict[str, Any] = {"cmd": "power_pi_off"}
    if delay_ms is not None:
        payload["delay_ms"] = int(delay_ms)
    return payload


def build_power_cal_cmd(rail: Optional[str] = None) -> Dict[str, Any]:
    """Build an ACS712 zero-current calibration command (default rail: motor)."""
    payload: Dict[str, Any] = {"cmd": "power_cal"}
    if rail is not None:
        payload["rail"] = str(rail).strip().lower()
    return payload


def build_fan_cmd(duty: Optional[int] = None, auto: Optional[bool] = None) -> Dict[str, Any]:
    """Build a body fan command: temperature-driven auto mode or a fixed duty (0-100 %)."""
    if auto:
        return {"cmd": "fan", "auto": True}
    if duty is None:
        raise ValueError("build_fan_cmd requires duty or auto=True")
    return {"cmd": "fan", "duty": int(duty)}


def build_settings_set_cmd(values: Dict[str, Any]) -> Dict[str, Any]:
    """Change user settings of the ESP (saved there). Keys and ranges: SETTINGS_BOUNDS."""
    return {"cmd": "settings_set", "set": dict(values)}


def build_i2c_scan_cmd() -> Dict[str, Any]:
    """Build the ESP32-S3 I2C bus inventory request (board chips, spare-socket sensors, unknowns)."""
    return {"cmd": "i2c_scan"}
