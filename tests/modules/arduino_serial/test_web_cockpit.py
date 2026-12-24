"""Web cockpit (web/cockpit.html) against the firmware that serves it and the Pi contract."""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from modules.arduino_serial.command_validators import TIME_SET_MIN_EPOCH, VALID_MENU_ACTS, VALID_MENU_TARGETS
from modules.arduino_serial.contract import build_time_set_cmd, validate_arduino_payload
from tools import build_cockpit

XMAIN = Path(__file__).resolve().parents[3] / "arduino" / "firmware" / "xMain"
PAGE = (XMAIN / "web" / "cockpit.html").read_text(encoding="utf-8")


def _read(rel: str) -> str:
    return (XMAIN / rel).read_text(encoding="utf-8")


def test_header_holds_the_current_page():
    header = _read("index.h")
    assert build_cockpit.packed_page(header) == build_cockpit.source_bytes(), "run: python tools/build_cockpit.py"
    assert "sizeof(COCKPIT_GZ)" in _read("net/xWebServer.h")


def test_every_address_the_page_uses_is_served():
    routes = set(re.findall(r's\.on\("([^"]+)"', _read("net/xWebServer.h")))
    used = set(re.findall(r'(?:getJson|fetchWithTimeout|x\.open)\((?:"POST",)?"(/[a-z]+)', PAGE))
    assert {"/panel", "/info", "/settings", "/request", "/send", "/log", "/update"} == used
    assert used <= routes


def test_every_command_of_the_page_exists_in_the_firmware():
    known = set(re.findall(r'cmd == F\("([a-z_0-9]+)"\)', _read("app/xCommands.h") + _read("app/xPowerCommands.h")))
    used = set(re.findall(r"""cmd:["']([a-z_]+)["']""", PAGE)) - {"hello"}
    used |= {"sit", "stand"}  # cmd:P.sit?"stand":"sit"
    assert used <= known, used - known


def test_menu_names_of_the_page_are_in_the_contract():
    acts = set(re.findall(r'\bact\("([a-z_]+)"', PAGE))
    assert acts and acts <= VALID_MENU_ACTS, acts - VALID_MENU_ACTS
    pages = PAGE.split("const PAGES=")[1].split("\n")[0]
    targets = set(re.findall(r'\["([a-z0-9_]+)",', pages)) | set(re.findall(r'goto_\("([a-z_]+)"', PAGE))
    assert len(targets) > 30 and targets <= VALID_MENU_TARGETS, targets - VALID_MENU_TARGETS


def test_page_reads_only_fields_the_robot_sends():
    json_h = _read("net/xPanelJson.h")
    panel, info = json_h.split("static inline void sendInfo(")
    sent = {name: set(re.findall(r'(?:doc\[|addList\(doc, )"(\w+)"', part)) for name, part in (("panel", panel), ("info", info))}
    render = PAGE.split("function render(){")[1].split("\nconst limits")[0]
    strip = PAGE.split("function strip(){")[1].split("\nfunction render")[0]
    used = set(re.findall(r"\bd\.([a-z_0-9]+)", render + strip)) | set(re.findall(r"\bP\.([a-z_0-9]+)", PAGE))
    assert used <= sent["panel"], used - sent["panel"]
    used = set(re.findall(r"\bI\.([a-z_0-9]+)", PAGE))
    assert used <= sent["info"], used - sent["info"]


def test_setting_groups_and_keys_match_the_table():
    rows = re.findall(r'^\s*X\(\w+,\s*"(\w+)",\s*"[^"]*",\s*"[^"]*",\s*"(\w+)"', _read("app/xSettings.h"), re.M)
    keys, groups = {r[0] for r in rows}, {r[1] for r in rows}
    assert set(re.findall(r'\bval\("(\w+)"\)', PAGE)) <= keys
    shown = set(re.findall(r'fields\("(\w+)"\)', PAGE)) | set(re.findall(r'\$\{g\("(\w+)"', PAGE))
    assert shown == groups


def test_lcd_copy_uses_the_glyphs_of_the_robot():
    table = _read("app/menu/xMenuDraw.h").split("LCD_GLYPHS[LCD_GLYPH_COUNT][8] = {")[1].split("};")[0]
    rows = re.findall(r"\{([\d,\s]+)\}", table)
    want = "".join(f"{int(v):02x}" for row in rows for v in row.split(","))
    assert re.search(r'const GLYPHS="([0-9a-f]+)"', PAGE).group(1) == want


def test_emergency_stop_skips_the_queue_and_driving_needs_a_held_stick():
    stop = PAGE.split("async function estop(){")[1].split("\nconst ")[0]
    assert stop.index("queue.splice(0)") < stop.index('"/send"') and "pump()" not in stop
    assert "cmd:'estop_clear',src:'web'" in PAGE
    # re-arming from a browser is not a sign of life from the Pi
    clear = _read("app/xCommands.h").split('cmd == F("estop_clear")')[1].split("return;\n  }")[0]
    assert clear.index('!= F("web")') < clear.index("g_linkEverAlive = true;")
    ms, ttl = (int(re.search(rf"{n}=(\d+)", PAGE).group(1)) for n in ("DRIVE_MS", "DRIVE_TTL"))
    assert ttl >= 2 * ms and "ttl_ms:DRIVE_TTL" in PAGE


# ---------- firmware update, event log, clock ----------
def test_update_needs_the_token_and_stops_the_motors_first():
    web = _read("net/xWebServer.h")
    start = web.split("const char *startUpdate(")[1].split("\n  }\n")[0]
    assert start.index("tokenConfigured()") < start.index("keyMatches(ctx)") < start.index("_estopRequested = 3;")
    assert start.index(".estop) return") < start.index("Update.begin(")
    assert 'const char *_updateError{"no_file"};' in web  # an empty request never restarts the robot
    assert '"update"' in web.split("kPrivileged[] = {")[1].split("};")[0]


def test_new_firmware_is_confirmed_only_after_running_with_the_network():
    main = _read("xMain.ino")
    assert 'extern "C" bool verifyRollbackLater() { return true; }' in main
    confirm = main.split("static void confirmFirmware(")[1].split("\n}\n")[0]
    assert confirm.index("isNetworkReady()") < confirm.index("esp_ota_mark_app_valid_cancel_rollback();")
    assert "OTA_CONFIRM_MS" in confirm


def test_event_log_waits_for_standstill():
    log = _read("app/xEventLog.h")
    assert "driving ||" in log.split("void tick(")[1].split("\n  }\n")[0]
    assert "g_eventLog.tick(millis(), robot.isDriving());" in _read("xMain.ino")


@pytest.mark.parametrize("bad", [None, True, "1", 5, 2**31])
def test_time_set(bad):
    assert validate_arduino_payload(build_time_set_cmd(time.time())) is None
    assert validate_arduino_payload({"cmd": "time_set", "epoch": bad}) is not None
    assert f"VALID_FROM = {TIME_SET_MIN_EPOCH};" in _read("app/xClock.h")
