"""The ESP settings table (app/xSettings.h) and its Pi-side mirror must not drift apart."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from modules.arduino_serial.contract import (
    SETTINGS_BOUNDS,
    build_settings_set_cmd,
    build_simple_cmd,
    validate_arduino_payload,
)

FW = Path(__file__).resolve().parents[3] / "arduino" / "firmware" / "xMain"
ROW = re.compile(
    r'^\s*X\((\w+),\s*"(\w+)",\s*"([^"]*)",\s*"([^"]*)",\s*"(\w+)",\s*(.+?),\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),'
    r'\s*"([^"]*)",\s*(nullptr|"[^"]*"),\s*(nullptr|"[^"]*")\)',
    re.M,
)


def _rows() -> list[tuple[str, ...]]:
    table = (FW / "app" / "xSettings.h").read_text(encoding="utf-8")
    rows = ROW.findall(table)
    assert len(rows) == len(re.findall(r"^\s*X\(\w+,\s*\"", table, re.M)) == 28
    return rows


def test_bounds_match_the_firmware_table():
    assert {r[1]: (float(r[6]), float(r[7])) for r in _rows()} == {k: (float(a), float(b)) for k, (a, b) in SETTINGS_BOUNDS.items()}


def test_table_rows_are_usable_on_lcd_web_and_nvs():
    for _, key, lcd, web, _group, _def, lo, hi, step, unit, opts, web_opts in _rows():
        assert len(key) <= 15  # NVS key limit
        assert lcd.isascii() and unit.isascii() and web
        assert float(step) > 0 and float(lo) < float(hi)
        assert (opts == "nullptr") == (web_opts == "nullptr")
        if opts != "nullptr":
            count = int(float(hi)) + 1
            assert opts.isascii() and opts.count("|") == web_opts.count("|") == count - 1


def test_builders_and_validator():
    assert validate_arduino_payload(build_simple_cmd("settings_get")) is None
    assert validate_arduino_payload(build_settings_set_cmd({"speed": 700, "kd": 0.05})) is None
    for bad in ({}, {"speed": 50}, {"speed": "700"}, {"nope": 1}, {"avoid": True}):
        assert validate_arduino_payload(build_settings_set_cmd(bad)) is not None


@pytest.mark.parametrize("needle", ['"settings_set", ', 's.on("/settings", HTTP_GET'])
def test_settings_are_served_and_protected(needle):
    assert needle in (FW / "net" / "xWebServer.h").read_text(encoding="utf-8")
