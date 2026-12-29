"""The ears on the pins of the Pi 5, with a made-up lgpio."""
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from modules.expression.piservo.services import driver


@pytest.fixture
def pins(monkeypatch):
    calls = []

    def install(chips):
        def gpiochip_open(number):
            if number not in chips:
                raise RuntimeError("can not open gpiochip")
            calls.append(("open", number))
            return 70 + number

        monkeypatch.setitem(sys.modules, "lgpio", SimpleNamespace(
            gpiochip_open=gpiochip_open,
            gpiochip_close=lambda handle: calls.append(("close", handle)),
            tx_servo=lambda handle, gpio, width: calls.append((handle, gpio, width)),
        ))
        return calls

    return install


def test_an_ear_moves_and_is_let_go(pins):
    calls = pins({4, 0})
    ears = driver.create_pi_gpio_backend()
    ear = driver.Servo(driver.ServoConfig(gpio=12), backend=ears)
    ear.set_angle(90)
    ear.detach()
    ears.close()
    assert calls == [("open", 4), (74, 12, 1500), (74, 12, 0), ("close", 74)]
    assert ear.backend_name == "lgpio" and not ear.simulated


def test_an_older_pi_has_its_pins_on_chip_0(pins):
    calls = pins({0})
    driver.create_pi_gpio_backend()
    assert calls == [("open", 0)]


def test_without_pins_the_ears_say_that_they_are_simulated(pins):
    pins(set())
    ears = driver.create_pi_gpio_backend()
    ear = driver.Servo(driver.ServoConfig(gpio=12), backend=ears)
    assert ear.simulated and "gpiochip" in ears.reason
