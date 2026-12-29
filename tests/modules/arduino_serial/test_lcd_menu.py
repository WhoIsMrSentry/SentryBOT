"""Firmware parts in plain C++, compiled and run on this PC: LCD menu, sensor arithmetic, head motion."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
FLAGS = "-std=c++17 -Wall -Wextra -Werror -Itests/firmware_host/stub -Iarduino/firmware/xMain"


def _shell() -> list[str] | None:
    """A POSIX shell that has g++: this machine, or WSL on Windows."""
    if shutil.which("g++") and shutil.which("sh"):
        return ["sh", "-c"]
    if sys.platform == "win32" and shutil.which("wsl"):
        probe = subprocess.run(["wsl", "--", "sh", "-c", "command -v g++"], capture_output=True, timeout=60)
        if probe.returncode == 0:
            return ["wsl", "--", "sh", "-c"]
    return None


def _run(source: str) -> str:
    shell = _shell()
    if shell is None:
        pytest.skip("no g++ on this machine")
    script = f'd=$(mktemp -d) && g++ {FLAGS} {source} -o "$d/t" && "$d/t"; r=$?; rm -rf "$d"; exit $r'
    if shell[0] == "wsl":
        script = script.replace("$", "\\$")  # wsl.exe expands $ once before sh sees it
    run = subprocess.run([*shell, script], cwd=REPO_ROOT, capture_output=True, text=True, errors="replace", timeout=180)
    assert run.returncode == 0, run.stdout[-3000:] + run.stderr[-3000:]
    return run.stdout


def test_every_lcd_page_fits_and_every_key_works():
    """Renders every page: nothing may be cut off or off centre."""
    assert " 0 problems" in _run("tests/firmware_host/lcd_menu_host.cpp")


def test_bme280_arithmetic_matches_the_datasheet_example():
    assert "25.08 C, 1006.5" in _run("tests/firmware_host/bme280_host.cpp")


def test_the_head_starts_and_stops_softly_and_its_idle_motion_never_repeats():
    assert " 0 problems" in _run("tests/firmware_host/servo_motion_host.cpp")
