"""Contract and safety-invariant tests for single-board ESP32-S3 N16R8 firmware sources."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from modules.arduino_serial.contract_validators import SERVO_BOUNDS

REPO_ROOT = Path(__file__).resolve().parents[3]
XMAIN_DIR = REPO_ROOT / "arduino" / "firmware" / "xMain"
ESP_DIR = REPO_ROOT / "arduino" / "firmware" / "esp_bridge"
ARDUINO_CFG_YML = REPO_ROOT / "modules" / "arduino_serial" / "config" / "config.yml"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _extract_int_macro(source: str, name: str) -> int:
    match = re.search(rf"^\s*#define\s+{re.escape(name)}\s+(-?\d+)", source, re.MULTILINE)
    assert match is not None, f"Macro {name} not found"
    return int(match.group(1))


def test_esp32s3_mdns_port_and_heartbeat_align_with_pi_config():
    cfg_yml = yaml.safe_load(_read(ARDUINO_CFG_YML))
    xconfig = _read(XMAIN_DIR / "xConfig.h")

    mdns = re.search(r'#define\s+MDNS_HOSTNAME\s+"([^"]+)"', xconfig)
    assert mdns is not None
    port = _extract_int_macro(xconfig, "HTTP_PORT")
    hb_timeout = _extract_int_macro(xconfig, "HEARTBEAT_TIMEOUT_MS")
    pi_hb_ms = int(cfg_yml.get("heartbeat_ms", 0))

    expected_host = f"{mdns.group(1)}.local:{port}"
    assert expected_host in str(cfg_yml.get("esp_base_url", ""))
    assert 0 < pi_hb_ms < hb_timeout, f"Pi heartbeat ({pi_hb_ms}ms) must be lower than ESP32-S3 timeout ({hb_timeout}ms)"
    assert '#define WIFI_SSID ""' in xconfig
    assert '#define WIFI_PASS ""' in xconfig
    assert "BRIDGE_AUTH_TOKEN" in xconfig

    # Legacy dual-board esp_bridge sketch files must stay removed
    assert not (ESP_DIR / "esp_bridge.ino").exists()
    assert not (ESP_DIR / "UartHandler.cpp").exists()


def test_esp32s3_n16r8_gpio_map_is_conflict_free_and_psram_safe():
    xconfig = _read(XMAIN_DIR / "xConfig.h")

    active_pin_macros = [
        "STATUS_NEOPIXEL_PIN",
        "I2C_SDA_PIN",
        "I2C_SCL_PIN",
        "SPI_SCK_PIN",
        "SPI_MISO_PIN",
        "SPI_MOSI_PIN",
        "RFID_SS_PIN",
        "RFID_RST_PIN",
        "PIN_STEPPER1_STEP",
        "PIN_STEPPER1_DIR",
        "PIN_STEPPER2_STEP",
        "PIN_STEPPER2_DIR",
        "PIN_STEPPER_ENABLE",
        "HALL_PIN_0",
        "HALL_PIN_1",
        "ULTRA_TRIG_PIN",
        "ULTRA_ECHO_PIN",
        "LASER1_PIN",
        "LASER2_PIN",
        "BUZZER_LOUD_PIN",
        "BUZZER_QUIET_PIN",
        "DS18_PIN",
        "IR_PIN",
        "PIN_PAN",
        "PIN_TILT",
    ]
    assigned: dict[int, str] = {}
    # Flash (26-32), Octal PSRAM (33-37), Native USB OTG (19-20), UART0 (43-44), Strapping (0,3,45,46)
    forbidden_gpios = {0, 3, 19, 20, *range(26, 38), 43, 44, 45, 46}

    for macro in active_pin_macros:
        gpio = _extract_int_macro(xconfig, macro)
        assert 0 <= gpio <= 48, f"{macro}={gpio} out of ESP32-S3 range"
        assert gpio not in forbidden_gpios, f"{macro} uses reserved/PSRAM/USB/strapping GPIO {gpio}"
        assert gpio not in assigned, f"GPIO {gpio} collision between {assigned[gpio]} and {macro}"
        assigned[gpio] = macro

    assert _extract_int_macro(xconfig, "STATUS_NEOPIXEL_PIN") == 48
    assert _extract_int_macro(xconfig, "STATUS_NEOPIXEL_ENABLED") == 1
    assert _extract_int_macro(xconfig, "IR_PIN") == 38
    assert _extract_int_macro(xconfig, "SERVO_USE_PCA9685") == 0
    assert _extract_int_macro(xconfig, "EBYTE_ENABLED") == 0
    assert _extract_int_macro(xconfig, "PIN_PAN") == 42
    assert _extract_int_macro(xconfig, "PIN_TILT") == 47
    assert _extract_int_macro(xconfig, "PIN_PI_SERVO_1") == -1
    assert _extract_int_macro(xconfig, "PIN_PI_SERVO_2") == -1


def test_web_ui_servo_buttons_respect_mechanical_bounds_and_uses_cached_state():
    xconfig = _read(XMAIN_DIR / "xConfig.h")
    index_html = _read(XMAIN_DIR / "index.h")

    pan_min = _extract_int_macro(xconfig, "PAN_MIN")
    pan_max = _extract_int_macro(xconfig, "PAN_MAX")
    tilt_min = _extract_int_macro(xconfig, "TILT_MIN")
    tilt_max = _extract_int_macro(xconfig, "TILT_MAX")

    assert (float(pan_min), float(pan_max)) == SERVO_BOUNDS[0]
    assert (float(tilt_min), float(tilt_max)) == SERVO_BOUNDS[1]

    matches = re.findall(r"cmd:'set_servo'\s*,\s*index:(\d+)\s*,\s*deg:(\d+)", index_html)
    assert matches, "Expected raw servo buttons in xMain/index.h"
    for idx_s, deg_s in matches:
        idx, deg = int(idx_s), int(deg_s)
        lo, hi = SERVO_BOUNDS[idx]
        assert lo <= deg <= hi, f"Button deg={deg} outside SERVO_BOUNDS[{idx}]=({lo},{hi})"

    assert "cmd:'estop'" in index_html
    assert "cmd:'estop_clear'" in index_html
    assert "cmd:'status_led'" in index_html
    assert "fetchWithTimeout" in index_html and "AbortController" in index_html
    poll_section = index_html[index_html.index("async function pollSensors()"):]
    assert "/request" not in poll_section


def test_esp32s3_webserver_rtos_ipc_and_auth():
    web_h = _read(XMAIN_DIR / "net" / "xWebServer.h")
    state_h = _read(XMAIN_DIR / "net" / "xRobotState.h")
    xmain = _read(XMAIN_DIR / "xMain.ino")

    assert "xQueueCreate" in web_h and "xSemaphoreCreateMutex" in web_h
    assert "checkBridgeAuth" in web_h and "constantTimeEquals" in web_h
    assert '"/state"' in web_h and '"/healthz"' in web_h and '"/send"' in web_h and '"/request"' in web_h and '"/led"' in web_h
    assert "http_requests" in state_h and "cmd_dropped" in state_h and "led_state" in state_h
    assert "xTaskCreatePinnedToCore" in xmain and "g_webServer.begin()" in xmain


def test_xmain_firmware_safety_bugfixes_and_nonblocking_invariants():
    xmain = _read(XMAIN_DIR / "xMain.ino")
    xcommands = _read(XMAIN_DIR / "app" / "xCommands.h")
    xrobot = _read(XMAIN_DIR / "xRobot.h")
    xservo = _read(XMAIN_DIR / "actuators" / "xServoBus.h")
    xstepper = _read(XMAIN_DIR / "actuators" / "xStepperPair.h")
    xultra = _read(XMAIN_DIR / "peripherals" / "xUltrasonic.h")
    xhall = _read(XMAIN_DIR / "peripherals" / "xHallEncoder.h")
    xbuzzer = _read(XMAIN_DIR / "peripherals" / "xBuzzer.h")
    xds18 = _read(XMAIN_DIR / "peripherals" / "xDs18b20.h")
    xlcd = _read(XMAIN_DIR / "app" / "xLcdHub.h")
    xirmenu = _read(XMAIN_DIR / "app" / "xIrMenuController.h")
    xnvs = _read(XMAIN_DIR / "xNvsStorage.h")
    xproto = _read(XMAIN_DIR / "xProtocol.h")
    xconfig = _read(XMAIN_DIR / "xConfig.h")
    xled = _read(XMAIN_DIR / "peripherals" / "xStatusLed.h")

    # ESP32-S3 Watchdog, NVS Storage, and safe E-STOP invariants
    assert "<esp_task_wdt.h>" in xmain
    assert "esp_task_wdt_reset()" in xmain and "esp_task_wdt_add(" in xmain
    assert "<esp_task_wdt.h>" in xstepper and "setEnable(false)" in xstepper
    assert "setMinPulseWidth" in xstepper
    assert "SentryStorage::load" in xmain
    assert "<Preferences.h>" in xnvs
    assert "clearEstop()" in xrobot and "setEnable(false)" in xrobot
    assert "_estopped" in xservo and "MODE2" in xservo and "driverReady = false" in xservo and "hasValidPin" in xservo
    assert "ledcAttachChannel" in xservo and "SERVO_NATIVE_ESP32_LEDC" in xservo
    assert "servo_pca9685" in _read(XMAIN_DIR / "net" / "xWebServer.h")
    assert 'cmd == F("estop_clear")' in xcommands
    assert 'cmd == F("status_led")' in xcommands

    # Bugfix checks: policy bounds, skate Ki/Kd, IMU polling, E-STOP in virtual menu
    assert "robot.writePoseLimited(pose)" in xcommands
    assert "skateKi" in xrobot and "skateKd" in xrobot
    assert "IMU_POLL_MS" in xmain
    assert xirmenu.count("robot.isEstopped()") >= 5

    # Non-blocking peripherals: interrupt ultrasonic (ESP32 branch), interrupt hall, LEDC dual buzzer, async DS18
    ultra_esp32 = xultra.split("bool measureIfDue(unsigned long intervalMs)")[1].split("#else")[0]
    assert "pulseIn(" not in ultra_esp32 and "attachInterruptArg" in xultra
    assert "attachInterruptArg" in xhall
    assert "ledcWriteTone" in xbuzzer
    assert "setWaitForConversion(false)" in xds18 and "hasOverheat()" in xds18
    assert "emitNeopixelRequest(" in xds18
    assert "SERIAL_IO.read()" not in xlcd
    assert "parseJsonStringAfter" in xproto and "ReplyScope" in xproto

    # Onboard NeoPixel status indicator states & Adafruit_NeoPixel driver present
    assert "Adafruit_NeoPixel" in xled and "NEO_GRB + NEO_KHZ800" in xled
    for st in ("LED_OVERHEAT_ALERT", "LED_ESTOP_HB_TIMEOUT", "LED_ESTOP_MANUAL", "LED_STALL_FAULT", "LED_SKATE_DRIVE", "LED_READY_IDLE", "LED_STANDBY"):
        assert st in xled

    # Ownership UID never hardcoded in firmware; config guards intact
    assert "F3A186A5" not in xmain
    assert "isOwnerUid" not in xmain
    assert _extract_int_macro(xconfig, "IR_HW_ENABLED") == 1
    assert "DISABLE_LED_FEEDBACK" in _read(XMAIN_DIR / "peripherals" / "xIrKeyReader.h")
    assert "#error" in xconfig and "!SERVO_USE_PCA9685" in xconfig

    # Handoff matches ESP32-S3-N16R8 single board (no bloated duplicate validation loop)
    handoff = _read(XMAIN_DIR / "PCB_AGENT_HANDOFF.md")
    assert "ESP32-S3" in handoff and "N16R8" in handoff and "GPIO 48" in handoff
    assert "Tasarım doğrulama kaydı 2000" not in handoff
