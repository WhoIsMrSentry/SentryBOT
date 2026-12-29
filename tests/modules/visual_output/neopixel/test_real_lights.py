"""The lights on the Pi's SPI line. The made-up pi5neo turns the pictures into light bits as the real one does."""
from __future__ import annotations

from enum import Enum
import sys
from types import SimpleNamespace

import pytest

from modules.visual_output.neopixel.config_loader import load_config
from modules.visual_output.neopixel.services.driver import NeoDriver, NeoDriverConfig


class EPixelType(Enum):
    RGB = "RGB"
    GRB = "GRB"


class Pi5Neo:
    """What pi5neo 1.1 does: puts the colours in the order of `pixel_type`, waits 0.1 s if not told otherwise."""

    opened = True

    def __init__(self, spi_device, num_leds, spi_speed_khz, pixel_type=EPixelType.GRB, quiet_mode=False):
        self.device, self.speed, self.kind = spi_device, spi_speed_khz, pixel_type
        self.leds = [(0, 0, 0)] * num_leds
        self.sent, self.waited = [], []

    def set_led_color(self, index, red, green, blue):
        self.leds[index] = (red, green, blue)

    def clear_strip(self):
        self.leds = [(0, 0, 0)] * len(self.leds)

    def update_strip(self, sleep_duration=0.1):
        if not self.opened:
            raise OSError(9, "Bad file descriptor")
        grb = self.kind is EPixelType.GRB
        self.sent = [(g, r, b) if grb else (r, g, b) for r, g, b in self.leds]
        self.waited.append(sleep_duration)


@pytest.fixture
def lights(monkeypatch):
    monkeypatch.setitem(sys.modules, "pi5neo", SimpleNamespace(Pi5Neo=Pi5Neo, EPixelType=EPixelType))

    def make(**hardware):
        settings = {**load_config()["hardware"], "max_brightness": 1.0, "max_current_ma": 0, **hardware}
        return NeoDriver(NeoDriverConfig.from_config(settings))

    return make


@pytest.mark.parametrize(("order", "on_the_wire"), [("GRB", (20, 10, 30)), ("RGB", (10, 20, 30)), ("BRG", (30, 10, 20))])
def test_the_strip_gets_the_colours_once_in_its_own_order(lights, order, on_the_wire):
    driver = lights(order=order)
    driver.fill(10, 20, 30)
    assert driver._strip._neo.sent[0] == on_the_wire


def test_speed_and_pause_fit_the_lights(lights):
    driver = lights()
    driver.fill(1, 2, 3)
    strip = driver._strip._neo
    assert strip.speed == 800 and strip.device == "/dev/spidev0.0" and len(strip.sent) == 23
    assert 0.0003 <= max(strip.waited) <= 0.002  # long enough to take the picture over, short enough for 40 a second
    assert driver.power_status()["simulated"] is False


def test_a_closed_spi_line_is_not_called_lights(lights, monkeypatch):
    monkeypatch.setattr(Pi5Neo, "opened", False)
    status = lights().power_status()
    assert status["simulated"] is True and status["backend"] == "sim" and "Bad file descriptor" in status["error"]


def test_simulated_on_purpose_is_no_error(lights):
    assert lights(backend="sim").power_status()["error"] == ""


def test_the_limits_of_the_settings_reach_the_driver():
    cfg = NeoDriverConfig.from_config({"max_brightness": 0.2, "max_current_ma": "300", "num_leds": 5, "segments": []})
    assert (cfg.max_brightness, cfg.max_current_ma, cfg.num_leds, cfg.speed_khz) == (0.2, 300, 5, 800)
