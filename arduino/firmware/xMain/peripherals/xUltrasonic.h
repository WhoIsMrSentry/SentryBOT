#ifndef SENTRY_PERIPHERALS_ULTRASONIC_H
#define SENTRY_PERIPHERALS_ULTRASONIC_H

#include <Arduino.h>
#include <math.h>
#include "../xConfig.h"

// Non-blocking HC-SR04 Ultrasonic driver for ESP32-S3.
// Eliminates the 10ms blocking pulseIn() freeze so steppers and safety loops
// keep deterministic timing even when the sensor is disconnected or out-of-range.
class Ultrasonic {
public:
  void begin(uint8_t trigPin, uint8_t echoPin) {
    _trig = trigPin;
    _echo = echoPin;
    pinMode(_trig, OUTPUT);
    digitalWrite(_trig, LOW);
    pinMode(_echo, INPUT);
    _lastMs = 0;
    _lastCm = NAN;
    _waiting = false;
    _echoDone = false;
    _echoRiseUs = 0;
    _echoDurUs = 0;
#if defined(ARDUINO_ARCH_ESP32)
    if (!_isrAttached) {
      attachInterruptArg(digitalPinToInterrupt(_echo), echoIsr, this, CHANGE);
      _isrAttached = true;
    }
#endif
  }

  // Trigger measurements on schedule and harvest completed echo pulses asynchronously.
  bool measureIfDue(unsigned long intervalMs) {
#if defined(ARDUINO_ARCH_ESP32)
    bool harvested = false;
    if (_echoDone) {
      noInterrupts();
      unsigned long dur = _echoDurUs;
      _echoDone = false;
      interrupts();
      _waiting = false;
      if (dur == 0 || dur > ULTRA_PULSE_TIMEOUT_US) {
        _lastCm = NAN;
      } else {
        _lastCm = (float)dur / 58.0f;
      }
      harvested = true;
    } else if (_waiting && (unsigned long)(micros() - _trigStartUs) > (ULTRA_PULSE_TIMEOUT_US + 1500UL)) {
      _waiting = false;
      _lastCm = NAN;
      harvested = true;
    }

    unsigned long now = millis();
    if (!_waiting && (now - _lastMs >= intervalMs)) {
      _lastMs = now;
      noInterrupts();
      _echoRiseUs = 0;
      _echoDurUs = 0;
      _echoDone = false;
      interrupts();

      digitalWrite(_trig, LOW);
      delayMicroseconds(2);
      digitalWrite(_trig, HIGH);
      delayMicroseconds(10);
      digitalWrite(_trig, LOW);
      _trigStartUs = micros();
      _waiting = true;
    }
    return harvested;
#else
    unsigned long now = millis();
    if (now - _lastMs < intervalMs) return false;
    _lastMs = now;

    digitalWrite(_trig, LOW);
    delayMicroseconds(2);
    digitalWrite(_trig, HIGH);
    delayMicroseconds(10);
    digitalWrite(_trig, LOW);

    unsigned long dur = pulseIn(_echo, HIGH, ULTRA_PULSE_TIMEOUT_US);
    _lastCm = (dur == 0) ? NAN : ((float)dur / 58.0f);
    return true;
#endif
  }

  float lastCm() const { return _lastCm; }

private:
#if defined(ARDUINO_ARCH_ESP32)
  // Out-of-line in xIsrHandlers.cpp to avoid Xtensa COMDAT .iram1 literal relocation
  static void IRAM_ATTR echoIsr(void *arg);
#endif

  uint8_t _trig{255};
  uint8_t _echo{255};
  unsigned long _lastMs{0};
  float _lastCm{NAN};
  bool _waiting{false};
  bool _isrAttached{false};
  unsigned long _trigStartUs{0};
  volatile unsigned long _echoRiseUs{0};
  volatile unsigned long _echoDurUs{0};
  volatile bool _echoDone{false};
};

#endif // SENTRY_PERIPHERALS_ULTRASONIC_H
