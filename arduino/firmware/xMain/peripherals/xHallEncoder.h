#ifndef SENTRY_PERIPHERALS_HALL_ENCODER_H
#define SENTRY_PERIPHERALS_HALL_ENCODER_H

#include <Arduino.h>
#include "../xConfig.h"

// Interrupt-driven Hall encoder reader on ESP32-S3 (with polling & analog fallback).
// Prevents missing wheel pulses during Wi-Fi / I2C / LCD activity.
class HallEncoder {
public:
  HallEncoder() = default;

  void begin(uint8_t pin, uint16_t pulsesPerRev = HALL_PULSES_PER_REV, bool analog = false, uint16_t threshold = HALL_ANALOG_THRESHOLD) {
    _pin = pin;
    _ppr = pulsesPerRev > 0 ? pulsesPerRev : 1;
    _analog = analog;
    _threshold = threshold;
    _count = 0;
    _lastDebounceUs = 0;
    _lastDebounceMs = 0;
    _reportedHigh = false;

    if (_analog) {
      pinMode(_pin, INPUT);
      int v = analogRead(_pin);
      _lastState = (v >= (int)_threshold) ? HIGH : LOW;
    } else {
      // Open-collector & push-pull friendly; PCB should also provide crisp external pull-up if open-collector.
      pinMode(_pin, INPUT_PULLUP);
      _lastState = digitalRead(_pin);
#if defined(ARDUINO_ARCH_ESP32)
      if (!_isrAttached) {
        attachInterruptArg(digitalPinToInterrupt(_pin), pulseIsr, this, RISING);
        _isrAttached = true;
      }
#endif
    }
  }

  // Called in loop(): handles analog threshold polling (or digital fallback on non-ESP32).
  void update() {
    if (_analog) {
      unsigned long now = millis();
      int v = analogRead(_pin);
      int s = (v >= (int)_threshold) ? HIGH : LOW;
      if (s != _lastState) {
        _lastDebounceMs = now;
        _lastState = s;
      } else if (s == HIGH) {
        if ((long)(now - _lastDebounceMs) >= (long)_debounceMs) {
          if (!_reportedHigh) {
            _reportedHigh = true;
            _count = _count + 1;
          }
        }
      } else {
        _reportedHigh = false;
      }
      return;
    }

#if !defined(ARDUINO_ARCH_ESP32)
    unsigned long now = millis();
    int s = digitalRead(_pin);
    if (s != _lastState) {
      _lastDebounceMs = now;
      _lastState = s;
    } else if (s == HIGH) {
      if ((long)(now - _lastDebounceMs) >= (long)_debounceMs) {
        if (!_reportedHigh) {
          _reportedHigh = true;
          _count = _count + 1;
        }
      }
    } else {
      _reportedHigh = false;
    }
#endif
  }

  void reset() {
    noInterrupts();
    _count = 0;
    interrupts();
  }

  unsigned long getCount() const {
    noInterrupts();
    unsigned long c = _count;
    interrupts();
    return c;
  }

  void setPulsesPerRev(uint16_t ppr) { _ppr = (ppr > 0) ? ppr : 1; }
  uint16_t getPulsesPerRev() const { return _ppr; }
  float getRevolutions() const { return (float)getCount() / (float)_ppr; }

  void setDebounceMs(unsigned long ms) {
    _debounceMs = ms;
    _debounceUs = ms * 1000UL;
  }

  void setAnalogMode(bool a, uint16_t threshold = HALL_ANALOG_THRESHOLD) {
    _analog = a;
    _threshold = threshold;
  }

private:
#if defined(ARDUINO_ARCH_ESP32)
  // Out-of-line in xIsrHandlers.cpp to avoid Xtensa COMDAT .iram1 literal relocation
  static void IRAM_ATTR pulseIsr(void *arg);
#endif

  uint8_t _pin{255};
  uint16_t _ppr{4};
  bool _analog{false};
  uint16_t _threshold{HALL_ANALOG_THRESHOLD};
  volatile unsigned long _count{0};
  int _lastState{LOW};
  bool _reportedHigh{false};
  bool _isrAttached{false};
  unsigned long _lastDebounceMs{0};
  volatile unsigned long _lastDebounceUs{0};
  unsigned long _debounceMs{HALL_DEBOUNCE_MS};
  volatile unsigned long _debounceUs{(unsigned long)HALL_DEBOUNCE_MS * 1000UL};
};

#endif // SENTRY_PERIPHERALS_HALL_ENCODER_H
