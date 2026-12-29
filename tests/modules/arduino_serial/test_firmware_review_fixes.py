"""Review-fix round: stepping, obstacle reverse, HTTP auth, battery protection, power readings,
heartbeat, motion contract, DS18B20, events over HTTP, PID speed, PDB Rev 2.7 sense."""

from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path

import pytest

from modules.arduino_serial.contract import (
    DRIVE_MAX_VALUE,
    DRIVE_TTL_MAX_MS,
    DRIVE_TTL_MIN_MS,
    MOVE_MAX_STEPS,
    STEPPER_MAX_POS_STEPS,
    STEPPER_MAX_SPEED,
    build_drive_cmd,
    build_move_cmd,
    build_turn_cmd,
    validate_arduino_payload,
)
from modules.arduino_serial.config_loader import DEFAULT_CONFIG
from modules.arduino_serial.services.estop_state import EstopState
from modules.arduino_serial.transports.esp_transport import EspTransportMixin, resolve_esp_api_key

REPO = Path(__file__).resolve().parents[3]
XMAIN = REPO / "arduino" / "firmware" / "xMain"


def _read(rel: str) -> str:
    return (XMAIN / rel).read_text(encoding="utf-8")


def _macro(source: str, name: str) -> str:
    match = re.search(rf"^\s*#define\s+{re.escape(name)}\s+([^\s/]+)", source, re.MULTILINE)
    assert match is not None, f"Macro {name} not found"
    return match.group(1)


def _num(source: str, name: str) -> float:
    return float(_macro(source, name).rstrip("fUL"))


# ---------- A1 / A10: stepping off the loop, slew-limited speed ----------
def test_steps_come_from_a_timer_isr_not_the_loop():
    isr = _read("xIsrHandlers.cpp")
    gen = _read("actuators/xStepGen.h")
    pair = _read("actuators/xStepperPair.h")
    cfg = _read("xConfig.h")
    assert "void IRAM_ATTR stepGenIsr()" in isr and "REG_WRITE(" in isr
    assert "timerAlarm(t, 1000000UL / STEPGEN_TICK_HZ" in gen
    assert "<AccelStepper.h>" not in pair and "run()" not in pair
    assert _num(cfg, "STEPPER_MAX_SPEED") * 2 <= _num(cfg, "STEPGEN_TICK_HZ")
    # velocity mode is slew-limited and position moves stop exactly in the ISR
    assert "accel = _velAccel;" in pair and "slew(a.speed, desired, accel * dt)" in pair
    assert "c.hasTarget && c.pos == c.target" in isr


def test_rfid_is_rate_limited_and_skipped_while_driving():
    xmain = _read("xMain.ino")
    assert "!robot.isDriving() && (unsigned long)(millis() - s_lastRfidPollMs) >= RFID_POLL_MS" in xmain
    assert _num(_read("xConfig.h"), "RFID_POLL_MS") >= 200


def test_lcd_and_ds18_work_is_spread_over_loop_passes():
    lcd = _read("peripherals/xLcdDisplay.h")
    ds18 = _read("peripherals/xDs18b20.h")
    assert "flushCells(LCD_CHARS_PER_SERVICE)" in lcd and "if (!_async) flushCells(255);" in lcd
    assert "g_lcd1.setAsync(true)" in _read("xMain.ino")
    assert "harvestOne(_harvestIdx++)" in ds18 and "harvestTemperatures" not in ds18


# ---------- A2: obstacle reverse never latches ----------
def test_obstacle_reverse_needs_confirmation_and_ends():
    xmain = _read("xMain.ino")
    cfg = _read("xConfig.h")
    assert _num(cfg, "AVOID_CONFIRM_HITS") >= 2 and _num(cfg, "AVOID_MAX_REVERSE_MS") > 0
    avoid = xmain.split("static inline bool tickAvoid(")[1].split("\n}\n")[0]
    assert "robot.getDriveCmd() > 0.1f" in avoid, "only while driving forward"
    assert "AVOID_MAX_REVERSE_MS" in avoid and "robot.stopMotion()" in avoid
    assert "robot.setDriveCmd(AVOID_REVERSE_SPEED);\n#if LCD_ENABLED" not in xmain


# ---------- A3: HTTP auth, AP, host key ----------
def test_http_refuses_privileged_commands_without_token():
    web = _read("net/xWebServer.h")
    privileged = web.split("kPrivileged[] = {")[1].split("};")[0]
    for cmd in ("drive", "move", "stepper", "laser", "estop_clear", "power_rail", "power_pi_off", "set_servo"):
        assert f'"{cmd}"' in privileged, cmd
    for cmd in ("estop", "hb", "hello", "get_state", "power_status"):
        assert f'"{cmd}"' not in privileged, cmd
    assert "auth_token_not_configured" in web and "http_cmd_refused_no_token" in web
    assert 'if (!authorize(ctx, reqDoc["cmd"] | "")) return;' in web


def test_soft_ap_needs_a_password_and_drops_when_sta_is_back():
    web = _read("net/xWebServer.h")
    assert "if (strlen(WIFI_AP_PASS) < 8)" in web and "WiFi.softAP(WIFI_AP_SSID);" not in web
    assert "if (_apActive) stopSoftAp();" in web
    example = _read("local_config.h.example")
    assert '#define BRIDGE_AUTH_TOKEN ""' in example and '#define WIFI_AP_PASS ""' in example
    assert "SENTRYBOT_ESP_API_KEY" in example


class _FakeResp:
    def __init__(self, data, status=200):
        self._data = data
        self.status_code = status
        self.text = ""

    def json(self):
        return self._data


class _FakeClient:
    def __init__(self, data=None, fail_first=0):
        self.calls = []
        self.data = data or {"ok": True}
        self.fail_first = fail_first

    def _record(self, method, url, kwargs):
        self.calls.append((method, url, kwargs))
        if self.fail_first > 0:
            self.fail_first -= 1
            raise TimeoutError("slow")
        return _FakeResp(self.data)

    def post(self, url, **kwargs):
        return self._record("POST", url, kwargs)

    def get(self, url, **kwargs):
        return self._record("GET", url, kwargs)


class _Bridge(EspTransportMixin):
    def __init__(self, client, key=""):
        self.cfg = dict(DEFAULT_CONFIG)
        self._logger = logging.getLogger("test.esp")
        self._esp_base_url = "http://esp"
        self._esp_send_path = "/send"
        self._esp_timeout = 2.5
        self._esp_connect_timeout = 1.5
        self._esp_fail_streak = 0
        self._esp_paused_until = 0.0
        self._esp_pause_after = 5
        self._esp_pause_sec = 120.0
        self._esp_pause_logged = False
        self._esp_http = client
        self._esp_lock = threading.RLock()
        self._esp_mode = True
        self._esp_api_key = key
        self.estop_state = EstopState()
        self.ingested = []

    def _ingest_message(self, msg):
        self.ingested.append(msg)


def test_host_sends_api_key_from_env_only_when_set(monkeypatch):
    monkeypatch.setenv("SENTRYBOT_ESP_API_KEY", "s3cr3t-token")
    assert resolve_esp_api_key(DEFAULT_CONFIG) == "s3cr3t-token"
    client = _FakeClient()
    _Bridge(client, key="s3cr3t-token")._esp_post("/request", payload={"cmd": "hello"})
    assert client.calls[-1][2]["headers"] == {"X-API-Key": "s3cr3t-token"}
    bare = _FakeClient()
    _Bridge(bare)._esp_post("/request", payload={"cmd": "hello"})
    assert "headers" not in bare.calls[-1][2]


# ---------- B8: heartbeat ----------
def test_heartbeat_is_short_retried_and_ignores_the_pause():
    cfg = DEFAULT_CONFIG
    worst = (cfg["esp_heartbeat_timeout_sec"] + cfg["esp_heartbeat_connect_timeout_sec"]) * (1 + cfg["esp_heartbeat_retries"])
    assert worst < 4.5, "a failing heartbeat cycle must stay inside HEARTBEAT_TIMEOUT_MS"
    client = _FakeClient(fail_first=1)
    bridge = _Bridge(client)
    bridge._esp_paused_until = time.monotonic() + 100.0  # bridge paused after earlier failures
    assert bridge._esp_heartbeat({"cmd": "hb"})["ok"] is True
    assert len(client.calls) == 2 and client.calls[-1][2]["timeout"] == (0.6, 1.0)
    assert bridge._esp_fail_streak == 0


# ---------- B12: events over HTTP ----------
def test_events_are_polled_and_history_is_not_replayed():
    client = _FakeClient({"ok": True, "seq": 5, "events": [{"seq": 5, "event": {"event": "estop"}}]})
    bridge = _Bridge(client)
    bridge._esp_event_seq = None
    assert bridge.poll_esp_events() == 0 and bridge._esp_event_seq == 5
    client.data = {"ok": True, "seq": 6, "events": [{"seq": 6, "event": {"ok": True, "event": "fuse_pi_blown"}}]}
    assert bridge.poll_esp_events() == 1
    assert bridge.ingested == [{"ok": True, "event": "fuse_pi_blown"}]
    assert client.calls[-1][2]["params"] == {"since": 5}
    web = _read("net/xWebServer.h")
    assert 's.on("/events"' in web and "eventsSince(" in _read("net/xRobotState.h")


def test_tilt_stop_runs_without_serial_telemetry():
    xmain = _read("xMain.ino")
    imu_block = xmain.split("robot.imu.read();\n    detectReflexEvents();")
    assert len(imu_block) == 2, "reflexes run on every IMU poll"
    assert 'triggerSafetyEstop(F("tilt"))' in xmain


# ---------- A4: battery protection ----------
def test_unknown_pack_gets_a_loud_warning_and_a_generic_cut():
    cfg = _read("xConfig.h")
    manager = _read("app/xPowerManager.h")
    assert _num(cfg, "PDB_GENERIC_CUT_ENABLED") == 1 and _num(cfg, "PDB_ASSUME_DC_SUPPLY") == 0
    assert (_num(cfg, "PDB_GENERIC_12V_WARN_V"), _num(cfg, "PDB_GENERIC_12V_CUT_V"), _num(cfg, "PDB_GENERIC_12V_OFF_V")) == (12.2, 12.0, 11.8)
    assert "setFault(PWR_FAULT_PROFILE, missing)" in manager and "armGeneric(restVoltage())" in manager
    assert "PDB_PROFILE_WARN_PERIOD_MS" in manager


def test_lead_acid_cuts_at_12_0_and_11_8_volts_rest():
    cfg = _read("xConfig.h")
    assert round(_num(cfg, "PDB_LEADACID_CUT_V_CELL") * 6, 2) == 12.0
    assert round(_num(cfg, "PDB_LEADACID_OFF_V_CELL") * 6, 1) == 11.8
    assert "{1967, 0}" in _read("app/xBatteryModel.h")


def test_after_pi_off_the_board_goes_to_minimum_draw():
    manager = _read("app/xPowerManager.h")
    sleep = _read("app/xPowerSleep.h")
    assert "enterLowPower(millis())" in manager and "PdbSleep::enter(" in manager
    assert "esp_deep_sleep_start()" in sleep and "gpio_hold_en((gpio_num_t)PIN_STEPPER_ENABLE)" in sleep
    assert "g_webServer.requestRadioOff()" in _read("xMain.ino") and "WiFi.mode(WIFI_OFF)" in _read("net/xWebServer.h")
    assert "PdbSleep::armed()" in _read("xMain.ino")


def test_pi_button_is_not_pressed_on_a_halted_pi():
    manager = _read("app/xPowerManager.h")
    shutdown = manager.split("} else if (level == PWR_POL_SHUTDOWN) {")[1].split("\n  }\n")[0]
    assert "if (!_snap.rail_pi) { finishPiOff(); return; }" in shutdown and "startPiShutdown(now);" in shutdown
    start = manager.split("void startPiShutdown(unsigned long now) {")[1].split("\n  }\n")[0]
    assert "if (running) pressPiButton(" in start and "armPiOff(running ?" in start
    # The menu switches the Pi off the same way, never by cutting its rail.
    user = manager.split("const char *shutdownPi() {")[1].split("\n  }\n")[0]
    assert "startPiShutdown(millis());" in user and "setRail" not in user


# ---------- B5-B7, C: power readings and Rev 2.7 ----------
def test_ads_timing_and_loss_handling():
    manager = _read("app/xPowerManager.h")
    assert _num(_read("xConfig.h"), "PDB_ADS_CONV_MS") >= 11
    tick = manager.split("void tickAds(unsigned long now) {")[1].split("\n  }\n")[0]
    assert tick.index("_ads.start(_adsCh)") < tick.index("_adsStartMs = millis()")
    lost = manager.split("void adsLost(unsigned long now) {")[1].split("\n  }\n")[0]
    assert "_snap.valid = false;" in lost and "setFault(PWR_FAULT_ADS, true)" in lost


def test_pi_and_5v_zeros_follow_the_motor_zero():
    manager = _read("app/xPowerManager.h")
    assert "return ch == PDB_ADS_CH_MOTOR ? _zeroMotor : _zeroMotor + _zeroOff[ch];" in manager


def test_identified_battery_is_held_until_power_loss():
    src = _read("app/xPowerSource.h")
    assert "if (_src == PWR_SRC_BATTERY && (_basis == PWR_BASIS_WINDOW || _basis == PWR_BASIS_EVIDENCE)) return;" in src


def test_rev27_soft_start_settle_time():
    assert _num(_read("xConfig.h"), "PDB_RAIL_SETTLE_MS") >= 400


def test_pcf_warm_reset_without_rtc_copy_uses_0xff():
    manager = _read("app/xPowerManager.h")
    bus = _read("peripherals/xPdbBus.h")
    assert "if (coldBoot || s_pdbLatchTag != (PDB_LATCH_MAGIC ^ s_pdbLatch)) return 0xFF;" in manager
    begin = bus.split("bool begin(uint8_t addr, uint8_t keepMask, uint8_t knownLatch) {")[1].split("\n  }\n")[0]
    assert "requestFrom" not in begin


# ---------- B11, B13, B14 ----------
def test_ds18_disconnect_is_nan_and_fans_fall_back():
    ds18 = _read("peripherals/xDs18b20.h")
    fan = _read("peripherals/xBodyFan.h")
    assert "if (t <= DEVICE_DISCONNECTED_C + 1.0f) t = NAN;" in ds18
    assert "if (isnan(bodyC) && isnan(convC)) return FAN_NO_TEMP_DUTY_PCT;" in fan


def test_pid_uses_pulse_period_speed():
    assert "float pulseRateHz() const" in _read("peripherals/xHallEncoder.h")
    assert "_hall[id]->pulseRateHz() * stepsPerHallPulse(id)" in _read("actuators/xStepperPair.h")
    assert "self->_periodUs = nowUs - self->_lastPulseUs;" in _read("xIsrHandlers.cpp")


def test_ir_menu_never_lights_lasers_during_estop():
    toggle = _read("app/xMenuBridge.h").split("static const char *toggleLaser(")[1].split("\n  }\n")[0]
    assert toggle.index("if (robot.isEstopped()) return") < toggle.index("g_lasers.set(")
    assert "g_lasers.off();" in _read("xMain.ino").split("void triggerSafetyEstop(")[1].split("\n}\n")[0]


def test_rearming_without_the_pi_does_not_stop_again():
    clear = _read("xMain.ino").split("bool clearSafetyEstop() {")[1].split("\n}\n")[0]
    assert clear.index("if (g_estopLoop.isPressed()) return false;") < clear.index("robot.clearEstop();")
    assert "if (g_hbTimedOut) g_linkEverAlive = false;" in clear


# ---------- B9 + B14: motion contract ----------
def test_drive_errors_when_it_cannot_act_and_zero_is_stop():
    cmds = _read("app/xCommands.h")
    motion = _read("app/xMotion.h")
    gate = motion.split("static inline const char *motionGate(")[1].split("\n}\n")[0]
    wheels = motion.split("static inline const char *wheelGate(")[1].split("\n}\n")[0]
    assert '"estopped"' in gate and '"not_in_sit_mode"' in gate and "return wheelGate();" in gate
    for reason in ("estopped", "motor_rail_off", "motor_fuse_blown"):
        assert f'"{reason}"' in wheels
    drive = motion.split("static inline const char *requestDrive(")[1].split("\n}\n")[0]
    assert "motionGate(sit)" in drive and "if (g_avoidReversing) return" in drive
    assert drive.index("motionGate(sit)") < drive.index("robot.setDriveCmd(v, turn, ttlMs)")
    assert 'if (v == 0 && turn == 0) { robot.stopMotion(); Protocol::sendOk(F("drive_stop")); return; }' in cmds
    # Every non-zero drive goes through the gate: Pi "drive", "track", "stepper" and the IR drive page alike.
    assert cmds.count("requestDrive(") == 3 and "motionGate(wantsSit(line))" in cmds
    assert "robot.setDriveCmd((" not in cmds
    assert 'cmd == F("move")' in cmds and "robot.moveRelative(left, right" in cmds


def test_turn_is_relative_and_motion_bounds_match_firmware():
    cfg = _read("xConfig.h")
    assert (DRIVE_MAX_VALUE, STEPPER_MAX_SPEED) == (int(_num(cfg, "SKATE_SPEED_LIMIT")), int(_num(cfg, "STEPPER_MAX_SPEED")))
    assert (MOVE_MAX_STEPS, STEPPER_MAX_POS_STEPS) == (int(_num(cfg, "STEPPER_MAX_MOVE_STEPS")), int(_num(cfg, "STEPPER_MAX_POS_STEPS")))
    turn = build_turn_cmd(300, speed=400)
    assert turn == {"cmd": "move", "left": 300, "right": -300, "speed": 400.0}
    assert validate_arduino_payload(turn) is None
    assert validate_arduino_payload(build_move_cmd(left=50)) is None
    assert validate_arduino_payload(build_drive_cmd(0)) is None
    assert (DRIVE_TTL_MIN_MS, DRIVE_TTL_MAX_MS) == (int(_num(cfg, "DRIVE_TTL_MIN_MS")), int(_num(cfg, "DRIVE_TTL_MAX_MS")))
    arc = build_drive_cmd(300, sit=True, turn=-120, ttl_ms=400)
    assert arc == {"cmd": "drive", "value": 300, "turn": -120, "ttl_ms": 400, "sit": True}
    assert validate_arduino_payload(arc) is None


def test_drive_dead_man_stops_the_wheels():
    robot = _read("xRobot.h")
    deadman = robot.split("void checkDriveDeadman()")[1].split("\n  }\n")[0]
    assert "_driveTtlMs == 0" in deadman and "stopMotion();" in deadman and "_driveTimedOut = true;" in deadman
    assert "checkDriveDeadman();" in robot.split("void update()")[1].split("\n  }\n")[0]
    assert "limitSkate(driveCmd + bal + _turnCmd), limitSkate(driveCmd + bal - _turnCmd)" in robot
    assert "robot.takeDriveTimeout()" in _read("xMain.ino")


def test_estop_button_latches_and_network_estop_needs_no_token():
    loop = _read("actuators/xEstopLoop.h")
    assert "_pressed = _armed && !closed;" in loop  # never trips on a build without the button
    ino = _read("xMain.ino")
    assert 'if (g_estopLoop.pressed(now)) triggerSafetyEstop(F("button"));' in ino
    assert "if (g_estopLoop.isPressed()) return false;" in ino  # no re-arm while the button is in
    drain = ino.split("static inline void drainIncomingCommands()")[1]
    assert drain.index("takeEstopRequest()") < drain.index("xQueueReceive")
    web = _read("net/xWebServer.h")
    auth = web.split("bool authorize(")[1].split("\n  }\n")[0]
    assert auth.index('strcmp(cmd, "estop") == 0') < auth.index("keyMatches(ctx)")
    assert web.count("flagEstop(reqDoc);") == 2


def test_imu_failure_invalidates_the_attitude():
    imu = _read("xImu.h")
    assert "getEvent(" not in imu.replace("Adafruit getEvent()", "")
    assert "if (++_fails >= IMU_FAIL_LIMIT)" in imu and "ready = false;" in imu
    assert "IMU_CAL_MAX_SPREAD_DEG" in imu
    assert "if (!robot.isDriving()) robot.imu.retry(now);" in _read("xMain.ino")


@pytest.mark.parametrize(
    "payload",
    [
        {"cmd": "drive", "value": "60"},
        {"cmd": "drive", "value": DRIVE_MAX_VALUE + 1},
        {"cmd": "drive", "value": 100, "turn": DRIVE_MAX_VALUE + 1},
        {"cmd": "drive", "value": 100, "ttl_ms": DRIVE_TTL_MIN_MS - 1},
        {"cmd": "drive", "value": 100, "ttl_ms": "400"},
        {"cmd": "move", "left": MOVE_MAX_STEPS + 1},
        {"cmd": "move", "left": "10"},
        {"cmd": "move"},
        {"cmd": "stepper", "id": 0, "mode": "vel", "value": STEPPER_MAX_SPEED + 1},
        {"cmd": "stepper", "id": 0, "mode": "pos", "value": "100"},
        {"cmd": "set_servo", "index": "0", "deg": 90},
    ],
)
def test_validators_reject_numeric_strings_and_unbounded_values(payload):
    assert validate_arduino_payload(payload) is not None


def test_host_stop_is_drive_zero_and_turn_is_relative():
    handlers = (REPO / "modules" / "agent_core" / "services" / "agent_handlers.py").read_text(encoding="utf-8")
    tools = (REPO / "modules" / "agent_core" / "services" / "tools" / "hardware_tools.py").read_text(encoding="utf-8")
    topomap = (REPO / "modules" / "autonomy" / "services" / "topomap_motion_executor.py").read_text(encoding="utf-8")
    for src in (handlers, tools):
        assert "build_drive_cmd(0)" in src and "build_turn_cmd(sign *" in src
    assert 'if kind == "turn":' in topomap and "build_turn_cmd(" in topomap
    router = (REPO / "modules" / "arduino_serial" / "api" / "router.py").read_text(encoding="utf-8")
    assert '@r.post("/estop/clear")' in router
