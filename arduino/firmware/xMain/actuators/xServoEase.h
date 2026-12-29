#ifndef ROBOT_SERVO_EASE_H
#define ROBOT_SERVO_EASE_H

#include <math.h>

// One servo that starts and stops softly: limited speed and limited acceleration.
// Plain C++, tested on the PC (tests/firmware_host/servo_motion_host.cpp). The Pi estimates the head
// angle with the same rule: HeadControlArbiter._ease.
struct ServoEase {
  float pos{0.0f};
  float vel{0.0f};

  void reset(float at) { pos = at; vel = 0.0f; }

  void step(float target, float maxSpeed, float accel, float dt) {
    if (dt > 0.05f) dt = 0.05f;  // the main loop hung: go on from here, do not catch up in one jump
    while (dt > 0.0f) {
      float h = fminf(dt, 0.01f);
      dt -= h;
      float left = target - pos, gain = accel * h;
      if (fabsf(left) < 0.01f && fabsf(vel) <= gain) { reset(target); return; }
      // the highest speed from which it can still stop in time, and never past the target
      float stop = sqrtf(gain * gain / 4 + 2 * accel * fabsf(left)) - gain / 2;
      float wanted = copysignf(fminf(fminf(stop, maxSpeed), fabsf(left) / h), left);
      vel += fmaxf(-gain, fminf(gain, wanted - vel));
      pos += vel * h;
    }
  }

  // Speed and acceleration with which a distance takes this long; never softer than `accel`.
  static void plan(float distance, float seconds, float accel, float &maxSpeed, float &useAccel) {
    distance = fabsf(distance);
    seconds = fmaxf(seconds, 0.02f);
    useAccel = fmaxf(accel, 4 * distance / (seconds * seconds));
    float reach = useAccel * seconds;
    maxSpeed = (reach - sqrtf(fmaxf(0.0f, reach * reach - 4 * useAccel * distance))) / 2;
  }
};

// A servo on its way to a target, at the usual speed or so that it arrives at a given moment.
struct ServoMove : ServoEase {
  float target{0.0f};

  void startAt(float deg) { reset(deg); target = deg; _timed = false; }

  // A new target ends a timed move: its speed was made for the old distance, which may have been one degree.
  void goTo(float deg) {
    if (deg != target) _timed = false;
    target = deg;
  }

  void arriveWithin(float seconds, float accel) {
    plan(target - pos, seconds, accel, _speed, _accel);
    _timed = true;
  }

  void useNormalSpeed() { _timed = false; }

  void advance(float speed, float accel, float dt) {
    if (_timed) step(target, _speed, _accel, dt);
    else step(target, speed, accel, dt);
    if (fabsf(target - pos) < 0.5f) _timed = false;
  }

private:
  bool _timed{false};
  float _speed{0.0f};
  float _accel{0.0f};
};

#endif // ROBOT_SERVO_EASE_H
