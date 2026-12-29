#ifndef SENTRY_APP_IDLE_MOTION_H
#define SENTRY_APP_IDLE_MOTION_H

#include <math.h>
#include <stdint.h>

// Small idle motion of the head: smooth noise, so it never repeats like the sine it replaced.
// Plain C++, tested on the PC (tests/firmware_host/servo_motion_host.cpp).
namespace IdleMotion {

// A number in -1..1 that belongs to a moment.
static inline float knot(uint32_t n, uint32_t axis) {
  uint32_t h = n * 2654435761u + axis * 974711u;
  h ^= h >> 15; h *= 2246822519u;
  h ^= h >> 13; h *= 3266489917u;
  h ^= h >> 16;
  return (float)(h & 0xFFFF) / 32767.5f - 1.0f;
}

// Glides from one number to the next; standing still for a moment at each of them.
static inline float drift(uint32_t ms, uint32_t stepMs, uint32_t axis) {
  uint32_t n = ms / stepMs;
  float t = (float)(ms % stepMs) / (float)stepMs;
  float ease = t * t * t * (t * (t * 6 - 15) + 10);
  float from = knot(n, axis);
  return from + (knot(n + 1, axis) - from) * ease;
}

// Degrees to add to the centre, never more than the amplitude. "Lively" also turns the head.
static inline void offset(uint32_t ms, float amplitude, uint32_t periodMs, bool lively, float &pan, float &tilt) {
  uint32_t slow = periodMs / 2 < 100 ? 100 : periodMs / 2, quick = slow * 2 / 5;
  tilt = amplitude * (0.75f * drift(ms, slow, 1) + 0.25f * drift(ms, quick, 2));
  pan = amplitude * (lively ? 0.7f : 0.25f) * drift(ms, slow * 3 / 2, 3);
}

} // namespace IdleMotion

#endif // SENTRY_APP_IDLE_MOTION_H
