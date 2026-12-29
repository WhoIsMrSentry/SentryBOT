// Head motion of the firmware on a PC: easing with an acceleration limit, and idle motion that never repeats.
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "actuators/xServoEase.h"
#include "app/xIdleMotion.h"

static int problems = 0;
#define CHECK(cond, ...) do { if (!(cond)) { problems++; printf(__VA_ARGS__); printf("\n"); } } while (0)

static const float DT = 0.005f, VMAX = 60.0f, ACC = 240.0f;

// Runs to the target and reports the time it took.
static float travel(ServoEase &s, float target, float vmax, float acc, float &peakV, float &peakA, float &over) {
  float t = 0, lastV = s.vel, from = s.pos;
  peakV = peakA = over = 0;
  while ((s.pos != target || s.vel != 0) && t < 10) {
    s.step(target, vmax, acc, DT);
    peakV = fmaxf(peakV, fabsf(s.vel));
    peakA = fmaxf(peakA, fabsf(s.vel - lastV) / DT);
    over = fmaxf(over, target > from ? s.pos - target : target - s.pos);
    lastV = s.vel;
    t += DT;
  }
  return t;
}

static void easing() {
  for (float target = 91; target <= 150; target += 7) {
    ServoEase s; s.reset(90);
    float v, a, over;
    float t = travel(s, target, VMAX, ACC, v, a, over);
    float d = target - 90, ideal = d > VMAX * VMAX / ACC ? d / VMAX + VMAX / ACC : 2 * sqrtf(d / ACC);
    CHECK(v <= VMAX + 0.01f, "too fast: %.1f", (double)v);
    CHECK(a <= ACC * 1.05f, "jerked: %.0f deg/s2 for %.0f deg", (double)a, (double)d);
    CHECK(over < 0.1f, "overshoot %.2f deg", (double)over);
    CHECK(fabsf(t - ideal) < 0.12f, "%.0f deg took %.2f s, expected %.2f", (double)d, (double)t, (double)ideal);
  }
  // a new target in the middle of a move: no jerk either
  ServoEase s; s.reset(60);
  float v, a, over, lastV = 0;
  for (int i = 0; i < 60; i++) s.step(120, VMAX, ACC, DT);
  lastV = s.vel;
  s.step(60, VMAX, ACC, DT);
  CHECK(fabsf(s.vel - lastV) <= ACC * DT * 1.05f, "reversed at once");
  travel(s, 60, VMAX, ACC, v, a, over);
  CHECK(s.pos == 60, "did not come back");
  // a long pause of the main loop must not throw the head past its target
  s.reset(90);
  s.step(120, VMAX, ACC, 0.4f);
  s.step(120, VMAX, ACC, 0.4f);
  s.step(120, VMAX, ACC, 0.4f);
  CHECK(s.pos <= 120.1f && s.pos >= 90, "thrown to %.1f", (double)s.pos);
  // a gesture that has to be done in time gets the acceleration it needs
  for (float ms = 150; ms <= 1500; ms += 150) {
    float speed, acc;
    ServoEase::plan(20, ms / 1000, ACC, speed, acc);
    s.reset(90);
    float t = travel(s, 110, speed, acc, v, a, over);
    CHECK(fabsf(t - ms / 1000) < 0.06f + 0.1f * ms / 1000, "20 deg in %.0f ms took %.0f", (double)ms, (double)(t * 1000));
  }
}

static void newTargetDuringATimedMove() {
  const float next[] = {120, 90, 91};
  for (float target : next) {
    ServoMove s; s.startAt(90);
    s.goTo(91);
    s.arriveWithin(0.6f, ACC);  // one degree in 600 ms: very slow
    for (int i = 0; i < 20; i++) s.advance(VMAX, ACC, DT);
    CHECK(s.pos < 90.5f, "arrived too soon: %.2f", (double)s.pos);
    s.goTo(target);
    float t = 0;
    while (s.pos != target && t < 20) { s.advance(VMAX, ACC, DT); t += DT; }
    // the same target again is no new one and still takes the time that was asked for
    CHECK(target == 91 ? t > 0.25f && t < 0.6f : t < 1.0f, "%.0f deg reached after %.2f s", (double)target, (double)t);
  }
  // a pose that is sent again without a time, or a new speed, moves on normally
  ServoMove s; s.startAt(90);
  s.goTo(150);
  s.arriveWithin(20, ACC);
  s.useNormalSpeed();
  float t = 0;
  while (s.pos != 150 && t < 20) { s.advance(VMAX, ACC, DT); t += DT; }
  CHECK(t < 2, "still slow: %.1f s", (double)t);
}

static void idle() {
  const float amp = 4, period = 4.5f;
  float lastPan = 0, lastTilt = 0, lastVel = 0, lo = 9, hi = -9, peakVel = 0, peakAcc = 0;
  int still = 0, n = 0;
  static float seen[24000];
  for (uint32_t ms = 0; ms < 240000; ms += 10, n++) {
    float pan, tilt;
    IdleMotion::offset(ms, amp, (uint32_t)(period * 1000), true, pan, tilt);
    CHECK(fabsf(pan) <= amp && fabsf(tilt) <= amp, "beyond the amplitude: %.1f %.1f", (double)pan, (double)tilt);
    if (n) {
      float vel = (tilt - lastTilt) / 0.01f;
      if (n > 1) peakAcc = fmaxf(peakAcc, fabsf(vel - lastVel) / 0.01f);
      peakVel = fmaxf(peakVel, fabsf(vel));
      if (fabsf(pan - lastPan) > 0.5f) still++;
      lastVel = vel;
    }
    lo = fminf(lo, tilt); hi = fmaxf(hi, tilt);
    seen[n] = tilt; lastPan = pan; lastTilt = tilt;
  }
  CHECK(hi - lo > amp, "hardly moves: %.1f deg", (double)(hi - lo));
  CHECK(still == 0, "jumps");
  CHECK(peakVel < 20 && peakAcc < 120, "hasty: %.0f deg/s, %.0f deg/s2", (double)peakVel, (double)peakAcc);
  // the old motion was one sine: shifted by its period it was the same again
  for (int lag = 100; lag <= 3000; lag += 50) {
    float xy = 0, xx = 0, yy = 0;
    for (int i = 0; i + lag < n; i++) { xy += seen[i] * seen[i + lag]; xx += seen[i] * seen[i]; yy += seen[i + lag] * seen[i + lag]; }
    CHECK(xy / sqrtf(xx * yy) < 0.75f, "repeats after %.1f s", (double)(lag * 0.01f));
  }
  float a, b, c, d;  // after weeks of running it is still smooth
  IdleMotion::offset(4000000000u, amp, 4500, true, a, b);
  IdleMotion::offset(4000000010u, amp, 4500, true, c, d);
  CHECK(fabsf(a - c) < 0.3f && fabsf(b - d) < 0.3f, "jumps after 46 days");
  float calmPan = 0, livelyPan = 0;
  for (uint32_t ms = 0; ms < 60000; ms += 50) {
    IdleMotion::offset(ms, amp, 4500, false, a, b); calmPan += fabsf(a);
    IdleMotion::offset(ms, amp, 4500, true, a, b); livelyPan += fabsf(a);
  }
  CHECK(livelyPan > 1.5f * calmPan && calmPan > 0, "calm and lively look alike");
}

int main() {
  easing();
  newTargetDuringATimedMove();
  idle();
  printf("servo motion: %d problems\n", problems);
  return problems ? 1 : 0;
}
