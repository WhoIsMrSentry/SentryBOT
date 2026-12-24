#ifndef SENTRY_PERIPHERALS_LASER_PAIR_H
#define SENTRY_PERIPHERALS_LASER_PAIR_H

#include <Arduino.h>
#include "../xConfig.h"

#if LASER_ENABLED
class LaserPair {
public:
  void begin(uint8_t pin1, uint8_t pin2){
    _p1 = pin1;
    _p2 = pin2;
    pinMode(_p1, OUTPUT);
    pinMode(_p2, OUTPUT);
    off();
  }

  void oneOn(uint8_t idx){ if (idx == 1 || idx == 2) set(_mask | idx); }
  void bothOn(){ set(3); }
  void off(){ set(0); }

  uint8_t mask() const { return _mask; } // bit 0 = laser 1, bit 1 = laser 2

  void set(uint8_t mask){
    if (mask) _sinceMs = millis();
    _mask = mask & 3;
    drive(_p1, _mask & 1);
    drive(_p2, _mask & 2);
  }

  // Eye safety: off again after maxMs without a new command (0 = never).
  bool expired(unsigned long now, unsigned long maxMs) const {
    return _mask && maxMs && (unsigned long)(now - _sinceMs) >= maxMs;
  }

private:
  static void drive(uint8_t pin, bool on){ digitalWrite(pin, (on == (bool)LASER_ACTIVE_HIGH) ? HIGH : LOW); }

  uint8_t _mask{0};
  unsigned long _sinceMs{0};
  uint8_t _p1{255};
  uint8_t _p2{255};
};
#endif

#endif // SENTRY_PERIPHERALS_LASER_PAIR_H
