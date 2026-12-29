"""Hall wheel encoder firmware contract: analog (JP_H0/1 1-2, default) vs digital (2-3) modes."""

from __future__ import annotations

import re
from pathlib import Path

XMAIN = Path(__file__).resolve().parents[3] / "arduino" / "firmware" / "xMain"


def _read(rel: str) -> str:
    return (XMAIN / rel).read_text(encoding="utf-8")


def _int_macro(source: str, name: str) -> int:
    match = re.search(rf"^\s*#define\s+{re.escape(name)}\s+(-?\d+)", source, re.MULTILINE)
    assert match is not None, f"Macro {name} not found"
    return int(match.group(1))


def test_analog_mode_is_default_with_hysteresis():
    cfg = _read("xConfig.h")
    assert _int_macro(cfg, "HALL_ANALOG_MODE") == 1, "boards ship with JP_H0/JP_H1 on AO (1-2)"
    trigger, release = _int_macro(cfg, "HALL_ANALOG_TRIGGER"), _int_macro(cfg, "HALL_ANALOG_RELEASE")
    assert trigger > release > 0
    assert _int_macro(cfg, "HALL_SAMPLE_HZ") >= 1000
    assert _int_macro(cfg, "HALL_BASELINE_SAMPLES") % 2 == 1, "median needs an odd sample count"
    assert _int_macro(cfg, "HALL_ANALOG_POLARITY") in (-1, 0, 1)
    assert "HALL_ANALOG_THRESHOLD" not in cfg, "single absolute threshold replaced by baseline +/- hysteresis"


def test_analog_sampling_is_timer_driven_with_boot_baseline():
    hall = _read("peripherals/xHallEncoder.h")
    assert "esp_timer_start_periodic" in hall and "1000000ULL / HALL_SAMPLE_HZ" in hall
    assert "sampleMedian()" in hall and "HALL_BASELINE_MAX_DEV" in hall
    assert "HALL_ANALOG_TRIGGER" in hall and "HALL_ANALOG_RELEASE" in hall
    assert "abs(d)" in hall, "either magnet pole must count"
    # The control loop no longer polls analogRead on ESP32 (only the non-ESP32 fallback does)
    update = hall.split("void update() {")[1].split("}")[0]
    assert "#if !defined(ARDUINO_ARCH_ESP32)" in update


def test_digital_mode_keeps_debounced_interrupt():
    hall = _read("peripherals/xHallEncoder.h")
    isr = _read("xIsrHandlers.cpp")
    assert "attachInterruptArg" in hall and "RISING" in hall
    assert "_debounceUs" in isr


def test_counter_reset_is_lock_free_across_cores():
    hall = _read("peripherals/xHallEncoder.h")
    assert "void reset() { _base = _count; }" in hall
    assert "noInterrupts()" not in hall
