// Lifetime counters shown on the "Istatistik" page, kept in NVS (written every STATS_SAVE_MS).
#ifndef SENTRY_APP_LIFE_STATS_H
#define SENTRY_APP_LIFE_STATS_H

#include <Arduino.h>
#include <Preferences.h>
#include "../xConfig.h"

class LifeStats {
public:
  void begin() {
    Preferences p;
    if (!p.begin("sentrystat", true)) return;
    _seconds = p.getULong("sec", 0);
    _turns = p.getDouble("turns", 0);
    _stops = p.getULong("stops", 0);
    p.end();
  }

  void countStop() { ++_stops; }

  void tick(unsigned long now, long pos0, long pos1, bool driving) {
    if ((unsigned long)(now - _lastMs) < 1000UL) return;
    _seconds += (now - _lastMs) / 1000UL;
    _lastMs += (now - _lastMs) / 1000UL * 1000UL;
    const long d0 = pos0 - _pos[0], d1 = pos1 - _pos[1];
    _pos[0] = pos0;
    _pos[1] = pos1;
    const float steps = 0.5f * (labs(d0) + labs(d1));
    if (steps < 2.0f * STEPPER_MAX_SPEED) _turns += steps / STEPPER_STEPS_PER_REV; // else: position was reset
    if (!driving && (unsigned long)(now - _savedMs) >= STATS_SAVE_MS) save(now);
  }

  void save(unsigned long now) {
    _savedMs = now;
    Preferences p;
    if (!p.begin("sentrystat", false)) return;
    p.putULong("sec", _seconds);
    p.putDouble("turns", _turns);
    p.putULong("stops", _stops);
    p.end();
  }

  uint32_t seconds() const { return _seconds; }
  uint32_t stops() const { return _stops; }
  uint32_t turns() const { return (uint32_t)_turns; }
  // NAN until WHEEL_DIAMETER_MM is filled in.
  float meters() const { return WHEEL_DIAMETER_MM > 0 ? (float)(_turns * PI * WHEEL_DIAMETER_MM / 1000.0) : NAN; }

private:
  uint32_t _seconds{0}, _stops{0};
  double _turns{0};
  long _pos[2] = {0, 0};
  unsigned long _lastMs{0}, _savedMs{0};
};

#endif // SENTRY_APP_LIFE_STATS_H
