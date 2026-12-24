"""Power board (PDB) contract: Pi builders/validators vs ESP32-S3 firmware sources and xConfig.h."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from modules.arduino_serial.command_validators import VALID_MENU_ACTS, VALID_MENU_TARGETS
from modules.arduino_serial.contract import (
    I2C_SPARE_SENSORS,
    POWER_BATTERY_CHEMISTRIES,
    POWER_EVENTS,
    POWER_FAULTS,
    POWER_PI_OFF_MAX_MS,
    POWER_PI_OFF_MIN_MS,
    POWER_POLICY_STATES,
    POWER_SOURCE_BASES,
    POWER_SOURCES,
    POWER_TELEMETRY_KEYS,
    active_power_faults,
    build_fan_cmd,
    build_i2c_scan_cmd,
    build_menu_act_cmd,
    build_power_cal_cmd,
    build_power_pi_off_cmd,
    build_power_rail_cmd,
    build_power_status_cmd,
    validate_arduino_payload,
    validate_power_event,
    validate_power_telemetry,
)

XMAIN = Path(__file__).resolve().parents[3] / "arduino" / "firmware" / "xMain"


def _read(rel: str) -> str:
    return (XMAIN / rel).read_text(encoding="utf-8")


def _macro(source: str, name: str) -> str:
    match = re.search(rf"^\s*#define\s+{re.escape(name)}\s+([^\s/]+)", source, re.MULTILINE)
    assert match is not None, f"Macro {name} not found"
    return match.group(1)


def _int_macro(source: str, name: str) -> int:
    return int(_macro(source, name), 0)


def _sample_power(**overrides):
    power = {
        "valid": True, "src": "adapter", "basis": "window", "v_in": 19.52, "i_in": 2.1,
        "p_in": 41.0, "i_pi": 1.2, "i_5v": 0.8, "i_motor": 0.4, "r_est": None,
        "soc_valid": True, "soc": 100.0, "soc_v": 100.0, "remaining_mah": None, "tte_min": None,
        "policy": "normal", "adapter_w": 200,
        "batt": {"chem": "none", "cells": 0, "cap_mah": 0},
        "rails": {"motor": True, "pi": True}, "pi_off_in_ms": 0,
        "zero_mv": [2500.0, 2500.0, 2500.0], "fan": {"duty": 40, "auto": True},
        "sense": {"head": True, "pi": True}, "faults": {name: False for name in POWER_FAULTS},
        "conv_c": None, "hw": {"ads": True, "pcf": True, "oled": True},
    }
    power.update(overrides)
    return power


@pytest.mark.parametrize(
    "payload",
    [
        build_power_status_cmd(),
        build_power_rail_cmd("motor", False),
        build_power_rail_cmd(" Motor ", True),
        build_power_rail_cmd("pi", True),
        build_power_pi_off_cmd(),
        build_power_pi_off_cmd(15000),
        build_power_cal_cmd(),
        build_power_cal_cmd("5v"),
        build_fan_cmd(auto=True),
        build_fan_cmd(duty=60),
        build_i2c_scan_cmd(),
        {"cmd": "menu_goto", "menu": "power"},
    ],
)
def test_power_builders_produce_valid_payloads(payload):
    assert validate_arduino_payload(payload) is None


@pytest.mark.parametrize(
    "payload, needle",
    [
        (build_power_rail_cmd("pi", False), "power_pi_off"),
        ({"cmd": "power_rail", "rail": "5v", "on": True}, "rail"),
        ({"cmd": "power_rail", "rail": "motor", "on": 1}, "boolean"),
        (build_power_pi_off_cmd(POWER_PI_OFF_MIN_MS - 1), "delay_ms"),
        (build_power_pi_off_cmd(POWER_PI_OFF_MAX_MS + 1), "delay_ms"),
        ({"cmd": "power_cal", "rail": "12v"}, "rail"),
        ({"cmd": "fan", "duty": 101}, "duty"),
        ({"cmd": "fan"}, "exactly one"),
        ({"cmd": "fan", "auto": True, "duty": 10}, "exactly one"),
        ({"cmd": "fan", "auto": False}, "auto"),
    ],
)
def test_power_validators_reject_unsafe_or_malformed(payload, needle):
    err = validate_arduino_payload(payload)
    assert err is not None and needle in err


def test_fan_builder_requires_a_mode():
    with pytest.raises(ValueError):
        build_fan_cmd()


def test_power_telemetry_validator():
    assert validate_power_telemetry(_sample_power()) is None
    battery = _sample_power(src="battery", basis="evidence", soc=42.5, policy="warn",
                            batt={"chem": "liion", "cells": 6, "cap_mah": 5000})
    assert validate_power_telemetry(battery) is None
    assert "missing" in validate_power_telemetry({"src": "adapter"})
    assert "src" in validate_power_telemetry(_sample_power(src="solar"))
    assert "soc" in validate_power_telemetry(_sample_power(soc=120))
    assert "rails" in validate_power_telemetry(_sample_power(rails={"motor": "on"}))


def test_firmware_handles_every_power_command_and_menu():
    cmds = _read("app/xPowerCommands.h")
    for cmd in ("power_status", "power_rail", "power_pi_off", "power_cal", "fan"):
        assert f'cmd == F("{cmd}")' in cmds, cmd
    assert '"use_power_pi_off"' in cmds, "firmware must refuse an abrupt Pi rail cut"
    assert "handlePowerCommand(cmd, line)" in _read("app/xCommands.h")
    types = _read("app/menu/xMenuTypes.h")
    names = set(re.findall(r'"([a-z0-9_]+)"', types.split("PAGE_NAMES[PG_COUNT] = {")[1].split("};")[0]))
    assert "menuPageFrom(menu.c_str())" in _read("app/xCommands.h")
    # "learn" only starts through menu_act; "laser" is an older name of the sound and light page
    assert names - {"learn"} | {"laser"} == VALID_MENU_TARGETS


def test_menu_actions_match_the_firmware_table():
    table = _read("app/xMenuBridge.h").split("static inline bool menuActFrom(")[1].split("\n}\n")[0]
    assert set(re.findall(r'\{"([a-z_]+)", ACT_', table)) == VALID_MENU_ACTS
    assert '"menu_act"' in _read("net/xWebServer.h").split("kPrivileged[] = {")[1].split("};")[0]
    ok = build_menu_act_cmd("probe_name", 2, 8)
    assert ok == {"cmd": "menu_act", "act": "probe_name", "a": 2, "b": 8} and validate_arduino_payload(ok) is None
    assert validate_arduino_payload({"cmd": "menu_act", "act": "drive"}) is not None
    assert validate_arduino_payload({"cmd": "menu_act", "act": "test", "a": -1}) is not None


def test_firmware_power_json_keys_and_enums_match_pi_contract():
    types_h = _read("app/xPowerTypes.h")
    emitted = set(re.findall(r'F\("([a-z_0-9]+)"\)', types_h)) | set(re.findall(r'\\"([a-z_0-9]+)\\":', types_h))
    missing = [k for k in POWER_TELEMETRY_KEYS if k not in emitted]
    assert not missing, f"firmware power JSON lacks {missing}"
    for names in (POWER_SOURCES, POWER_SOURCE_BASES, POWER_POLICY_STATES, POWER_BATTERY_CHEMISTRIES):
        for name in names:
            assert f'return "{name}";' in types_h, name
    manager = _read("app/xPowerManager.h")
    fired = set(re.findall(r'emit\("([a-z_]+)"', manager)) | set(re.findall(r'emitZero\(F\("([a-z_]+)"\)', manager))
    fired |= {name for name in POWER_FAULTS if f'return "{name}";' in types_h}  # emit(powerFaultName(f))
    assert "emit(powerFaultName(f))" in manager
    assert fired == set(POWER_EVENTS), f"events differ: {fired ^ set(POWER_EVENTS)}"


def test_xconfig_power_thresholds_and_addresses():
    cfg = _read("xConfig.h")
    warn, cut, shutdown = (_int_macro(cfg, n) for n in ("PDB_SOC_WARN_PCT", "PDB_SOC_MOTOR_CUT_PCT", "PDB_SOC_SHUTDOWN_PCT"))
    assert (warn, cut, shutdown) == (15, 10, 5)
    assert _int_macro(cfg, "PDB_PI_OFF_MIN_DELAY_MS") == POWER_PI_OFF_MIN_MS
    assert _int_macro(cfg, "PDB_PI_OFF_MAX_DELAY_MS") == POWER_PI_OFF_MAX_MS
    assert _int_macro(cfg, "PDB_PCF8574_ADDR") == 0x20
    assert _int_macro(cfg, "PDB_ADS1115_ADDR") == 0x48
    assert _int_macro(cfg, "PDB_OLED_ADDR") == 0x3C
    assert [_int_macro(cfg, f"PDB_PCF_BIT_{n}") for n in ("MOTOR", "PI", "PI_BTN")] == [0, 1, 4]
    assert [_int_macro(cfg, f"PDB_ADS_CH_{n}") for n in ("PI", "5V", "MOTOR", "VBUS")] == [0, 1, 2, 3]
    # ACS712 is ratiometric on the 5.20 V PDB supply: zero = Vcc/2, sensitivity scaled from the 5 V datasheet
    assert float(_macro(cfg, "PDB_ACS712_MV_PER_A_5V").rstrip("f")) == 66.0
    assert float(_macro(cfg, "PDB_ACS712_SUPPLY_V").rstrip("f")) == 5.20
    assert "(PDB_ACS712_MV_PER_A_5V * PDB_ACS712_SUPPLY_V / 5.0f)" in cfg and "(PDB_ACS712_SUPPLY_V * 500.0f)" in cfg
    assert "#error" in cfg and "WARN > MOTOR_CUT > SHUTDOWN" in cfg


def test_lcd_autoscan_never_probes_the_pdb_switch():
    xmain = _read("xMain.ino")
    scan = re.search(r"scanCandidates\[\]\s*=\s*\{([^}]*)\}", xmain)
    assert scan is not None
    assert "0x20" not in scan.group(1)
    assert "scanCandidates[si] == PDB_PCF8574_ADDR" in xmain


def test_body_fan_uses_low_frequency_pwm_on_gpio3():
    cfg = _read("xConfig.h")
    assert _int_macro(cfg, "FAN_PWM_PIN") == 3
    assert 20 <= _int_macro(cfg, "FAN_PWM_FREQ_HZ") <= 100
    fan_ch = _int_macro(cfg, "FAN_LEDC_CH")
    servo_last = _int_macro(cfg, "SERVO_LEDC_CH_BASE") + _int_macro(cfg, "SERVO_COUNT_TOTAL") - 1
    assert servo_last < fan_ch <= 7
    used = {_int_macro(cfg, m) for m in ("I2C_SDA_PIN", "I2C_SCL_PIN", "DS18_PIN", "IR_PIN", "PIN_PAN", "PIN_TILT")}
    assert 3 not in used
    # PDB Rev 2.4: 5 V fans on 5V_BODY are always powered, so cutting P0 must not stop them
    assert _int_macro(cfg, "FAN_ON_MOTOR_RAIL") == 0
    assert "!FAN_ON_MOTOR_RAIL || _snap.rail_motor" in _read("app/xPowerManager.h")


def test_hp_adapter_id_on_ds18_bus():
    cfg = _read("xConfig.h")
    ds18 = _read("peripherals/xDs18b20.h")
    assert _int_macro(cfg, "PDB_HPID_ENABLED") == 1
    assert {_int_macro(cfg, "PDB_HPID_FAMILY"), _int_macro(cfg, "PDB_HPID_FAMILY_ALT")} == {0x09, 0x89}
    assert _int_macro(cfg, "DS18_PIN") == 41
    # Temperature slots come from an own search filtered by family, never from the
    # DallasTemperature index (which counts the HP chip too).
    assert "validFamily(addr)" in ds18 and "getAddress(addr, i)" not in ds18
    # DS2502 Read Memory: Match ROM on the HP chip, 0xF0 + address, CRC8 of command/address checked
    assert "select(_hpAddr)" in ds18 and "0xF0, 0x00, 0x00" in ds18 and "OneWire::crc8(cmd" in ds18
    assert '\\"info\\":\\"hp_id\\"' in ds18  # boot log line carrying the adapter's ID text
    assert "g_ds18.hpIdSeen()" in _read("app/xPowerManager.h")
    assert "PWR_BASIS_HPID" in _read("app/xPowerSource.h")


def test_power_manager_keeps_the_control_loop_nonblocking():
    manager = _read("app/xPowerManager.h")
    oled = _read("peripherals/xPdbOled.h")
    tick = manager.split("void tick(unsigned long now, bool driving)")[1].split("// --- Commands")[0]
    assert "delay(" not in tick
    assert "display()" not in oled.split("void service(")[1], "OLED must flush in chunks, not full frames"
    assert "triggerSafetyEstop(F(\"battery_low\"))" in manager
    assert "PDB_PI_HALT_MIN_WAIT_MS" in manager
    # Rail latch survives ESP soft/WDT resets instead of relying on a marginal pin read-back
    assert "RTC_NOINIT_ATTR" in manager and "pdbRecallLatch(coldBoot)" in manager


def test_pi_rail_never_cut_at_boot_and_zero_learned_while_off():
    cfg = _read("xConfig.h")
    manager = _read("app/xPowerManager.h")
    assert _int_macro(cfg, "PDB_BOOT_ZERO_PI_ON_POWERON") == 0, "cold-boot Pi zeroing browns the Pi out"
    assert "|| !piWas" in manager, "Pi zero only when its rail is already off"
    assert "idleZero(1, PDB_ADS_CH_PI, _snap.rail_pi, now)" in manager
    assert _int_macro(cfg, "PDB_IDLE_ZERO_AFTER_MS") > 0


def test_pi_halt_timer_is_primary_and_wake_falls_back_to_power_cycle():
    cfg = _read("xConfig.h")
    manager = _read("app/xPowerManager.h")
    assert _int_macro(cfg, "PDB_PI_HALT_DETECT") == 0, "halted Pi draw sits inside ACS712-30A noise"
    assert "PDB_PI_HALT_DROP_A" in manager and "_piAvg" in manager
    assert _int_macro(cfg, "PDB_PI_WAKE_TIMEOUT_MS") > 0 and _int_macro(cfg, "PDB_PI_CYCLE_OFF_MS") > 0
    assert 'if (g_linkAlive) return "pi_running";' in manager, "never press the button on a running Pi"
    assert "power_pi_cycle" in POWER_EVENTS


def test_power_fault_events_and_helpers():
    faulty = _sample_power(faults={name: name == "fuse_pi_blown" for name in POWER_FAULTS})
    assert validate_power_telemetry(faulty) is None
    assert active_power_faults(faulty) == ["fuse_pi_blown"]
    assert "faults" in validate_power_telemetry(_sample_power(faults={"fuse_pi_blown": "yes"}))
    assert validate_power_event({"ok": True, "event": "fuse_head_blown", "v_in": 19.5}) is None
    assert validate_power_event({"ok": True, "event": "power_fault_cleared", "fault": "fuse_motor_blown"}) is None
    assert set(POWER_FAULTS) >= {"fuse_motor_blown", "motor_switch_stuck", "ads_missing", "battery_profile_missing"}
    assert "fault" in validate_power_event({"ok": True, "event": "power_fault_cleared", "fault": "x"})
    assert "unknown" in validate_power_event({"ok": True, "event": "fuse_blown"})


def test_fuse_sense_reads_pcf_inputs_with_debounce():
    cfg = _read("xConfig.h")
    manager = _read("app/xPowerManager.h")
    bus = _read("peripherals/xPdbBus.h")
    # PDB Rev 2.7: P2 = VMOT sense, P3 = Pi 5V1 sense, P7 = head 5 V sense
    assert (_int_macro(cfg, "PDB_PCF_BIT_SENSE_MOTOR"), _int_macro(cfg, "PDB_PCF_BIT_SENSE_PI"),
            _int_macro(cfg, "PDB_PCF_BIT_SENSE_HEAD")) == (2, 3, 7)
    assert _int_macro(cfg, "PDB_SENSE_POLL_MS") == 500 and _int_macro(cfg, "PDB_SENSE_DEBOUNCE") == 3
    # Inputs stay latched high: begin() keeps only the P0/P1 rail bits, every other bit is written 1
    assert "(uint8_t)~keepMask" in bus and "bool readPort(uint8_t &port)" in bus
    assert "railMask()" in manager and "PDB_PCF_BIT_SENSE_HEAD" not in manager.split("static uint8_t railMask()")[1].split("}")[0]
    assert "setFault(PWR_FAULT_HEAD_FUSE, !_snap.sense_head)" in manager
    assert "setFault(PWR_FAULT_PI_FUSE, piOn && !_snap.sense_pi)" in manager
    # The VMOT sense replaces the old 0.05 A current heuristic
    assert "setFault(PWR_FAULT_MOTOR_FUSE, motorOn && !_snap.sense_motor)" in manager
    assert "setFault(PWR_FAULT_MOTOR_STUCK, motorOff && _snap.sense_motor)" in manager
    assert "PDB_MOTOR_RAIL_MIN_A" not in cfg and _int_macro(cfg, "PDB_MOTOR_DECAY_MS") >= 8000
    display = _read("app/xPowerDisplay.h")
    for text in ("KAFA SIGORTASI ATTI", "PI SIGORTASI ATTI", "MOTOR SIGORTASI ATTI", "PIL PROFILI YOK"):
        assert text in display


def test_converter_probes_labelled_by_rom_drive_fan_curve():
    cfg = _read("xConfig.h")
    ds18 = _read("peripherals/xDs18b20.h")
    fan = _read("peripherals/xBodyFan.h")
    assert '#define DS18_ROM_LABELS ""' in cfg and '#define DS18_CONV_PREFIX "conv"' in cfg
    assert (float(_macro(cfg, "FAN_CONV_ON_C").rstrip("f")), float(_macro(cfg, "FAN_CONV_FULL_C").rstrip("f"))) == (45.0, 65.0)
    assert float(_macro(cfg, "PDB_CONV_WARN_C").rstrip("f")) == 80.0
    assert "labelFor(addr)" in ds18 and "ds18_probe" in ds18
    assert "_conv[i] ? PDB_CONV_WARN_C : DS18_OVERHEAT_C" in ds18, "heat sinks must not trip the 60 C body alarm"
    assert "curve(convC, FAN_CONV_ON_C, FAN_CONV_FULL_C)" in fan
    assert "pdbMaxTempC(false), _snap.conv_c" in _read("app/xPowerManager.h")


def test_i2c_scan_identifies_spare_sensors_and_lcd_scan_skips_them():
    scan = _read("peripherals/xI2cScan.h")
    for name, addrs in I2C_SPARE_SENSORS.items():
        assert f'"{name}"' in scan, name
        for addr in addrs:
            assert f"case 0x{addr:02X}:" in scan, hex(addr)
    assert "I2cScan::report(SERIAL_IO, false)" in _read("xMain.ino")
    assert 'cmd == F("i2c_scan")' in _read("app/xCommands.h")
    xmain = _read("xMain.ino")
    candidates = re.search(r"scanCandidates\[\]\s*=\s*\{([^}]*)\}", xmain).group(1)
    probed = {int(tok, 16) for tok in re.findall(r"0x[0-9A-Fa-f]+", candidates)}
    reserved = {0x20, 0x29, 0x0D, 0x76, 0x77, 0x3C, 0x48, 0x68, 0x69}
    assert not probed & reserved, f"LCD auto-scan would grab {sorted(probed & reserved)}"
