// E-STOP button supervision. J_ESTOP sits in series with the shared stepper ENABLE line
// (GPIO21 -> button -> drivers, 10k pull-up and 10 nF on the driver side): pressing it cuts the
// drivers in hardware, but releasing it would let them run again. This probe lets the firmware
// latch a real e-stop: float GPIO21 with the weak pull-down for a moment and look at the level.
//   loop closed -> the board pull-up wins   -> HIGH
//   loop open   -> only the pull-down is left -> LOW
#ifndef ROBOT_ESTOP_LOOP_H
#define ROBOT_ESTOP_LOOP_H

#include <Arduino.h>
#include "../xConfig.h"
#if defined(ARDUINO_ARCH_ESP32)
#include <driver/gpio.h>
#endif

class EstopLoop {
public:
  // True while the button is confirmed open. Never true before a closed loop was seen once.
  bool pressed(unsigned long now) {
#if ESTOP_LOOP_ENABLED && defined(ARDUINO_ARCH_ESP32)
    if ((long)(now - _nextMs) < 0) return _pressed;
    bool closed = probeClosed();
    if (closed != _last) {
      _last = closed;
      _same = 0;
    }
    if (_same < ESTOP_LOOP_CONFIRM) _same++;
    bool sure = _same >= ESTOP_LOOP_CONFIRM;
    _nextMs = now + (sure ? ESTOP_LOOP_PERIOD_MS : 20UL);
    if (sure && closed) _armed = true;
    if (sure) _pressed = _armed && !closed;
    return _pressed;
#else
    (void)now;
    return false;
#endif
  }

  bool isPressed() const { return _pressed; }
  bool armed() const { return _armed; }

private:
#if ESTOP_LOOP_ENABLED && defined(ARDUINO_ARCH_ESP32)
  static bool probeClosed() {
    const gpio_num_t pin = (gpio_num_t)PIN_STEPPER_ENABLE;
    gpio_set_pull_mode(pin, GPIO_PULLDOWN_ONLY);
    gpio_set_direction(pin, GPIO_MODE_INPUT); // the output latch keeps the commanded level
    delayMicroseconds(30);                    // an open loop discharges the pin well within this
    bool high = gpio_get_level(pin) != 0;
    for (unsigned long t0 = micros(); !high && (unsigned long)(micros() - t0) < ESTOP_LOOP_RISE_US;) {
      high = gpio_get_level(pin) != 0;
    }
    gpio_set_direction(pin, GPIO_MODE_INPUT_OUTPUT);
    gpio_set_pull_mode(pin, GPIO_FLOATING);
    return high;
  }
#endif

  unsigned long _nextMs{0};
  uint8_t _same{0};
  bool _last{true};
  bool _armed{false};
  bool _pressed{false};
};

#endif // ROBOT_ESTOP_LOOP_H
