#ifndef ROBOT_STEPPER_PAIR_H
#define ROBOT_STEPPER_PAIR_H

#include <Arduino.h>
#include <math.h>
#if defined(ARDUINO_ARCH_ESP32)
#include <esp_task_wdt.h>
#elif defined(ARDUINO_ARCH_AVR)
#include <avr/wdt.h>
#endif
#include "../xConfig.h"
#include "../xNvsStorage.h"
#include "../peripherals/xHallEncoder.h"
#include "xStepGen.h"

void publishEventLine(const String &jsonLine); // xMain.ino: serial + HTTP /events

// Two wheel steppers (A4988 STEP/DIR + shared ENABLE). Pulses come from the StepGen timer ISR;
// this class only computes speeds in task context:
//  - velocity mode: commanded speed, slew-limited by STEPPER_VEL_ACCEL (no step jumps),
//  - position mode: trapezoidal profile v = min(vmax, sqrt(2*a*d)); the ISR stops exactly at target,
//  - optional Hall closed-loop speed PID (pulse-period speed estimate) with stall detection.
class StepperPair {
public:
  enum HomeResult : uint8_t { HOME_OK = 0, HOME_NO_LIMITS = 1, HOME_TIMEOUT = 2 };

  void begin() {
    StepGen::begin();
    if (PIN_LIMIT1 >= 0) { pinMode(PIN_LIMIT1, LIMIT_ACTIVE_LOW ? INPUT_PULLUP : INPUT); }
    if (PIN_LIMIT2 >= 0) { pinMode(PIN_LIMIT2, LIMIT_ACTIVE_LOW ? INPUT_PULLUP : INPUT); }
    #if defined(PIN_STEPPER_ENABLE) && PIN_STEPPER_ENABLE >= 0
      pinMode(PIN_STEPPER_ENABLE, OUTPUT);
      setEnable(false); // boot disabled until motion or explicit arming
    #endif
    for (int i = 0; i < 2; i++) {
      _axis[i] = Axis{};
      _pid[i].lastMs = millis();
      _pid[i].lastCount = 0;
      _lastMovementMs[i] = millis();
    }
    _lastUpdateUs = micros();
  }

  void setMaxSpeed(float v) { if (v > 0.0f) _maxSpeed = min(v, (float)STEPPER_MAX_SPEED); }
  void setAcceleration(float a) { if (a > 0.0f) { _accel = a; _velAccel = a; } }
  void setVelocityAccel(float a) { if (a > 0.0f) _velAccel = a; } // drive / PID / balance only
  float maxSpeed() const { return _maxSpeed; }

  void moveTo(long p1, long p2) { moveToOne(0, p1); moveToOne(1, p2); }
  void moveBy(long d1, long d2) { moveByOne(0, d1); moveByOne(1, d2); }

  void setSpeed(float v1, float v2) { setSpeedOne(0, v1); setSpeedOne(1, v2); }

  void setModeOne(uint8_t id, bool vel) { if (id <= 1) _axis[id].posMode = !vel; }

  void setSpeedOne(uint8_t id, float v) {
    if (id > 1) return;
    v = constrain(v, -_maxSpeed, _maxSpeed);
    if (fabsf(v) > 0.1f && !isEnabled()) setEnable(true);
    _axis[id].posMode = false;
    if (_pid[id].enabled && _hall[id]) _pid[id].targetSpeed = v;
    else _axis[id].cmd = v;
  }

  void moveToOne(uint8_t id, long p, float maxSps = 0.0f) {
    if (id > 1) return;
    if (!isEnabled()) setEnable(true);
    Axis &a = _axis[id];
    a.posMode = true;
    a.target = (int32_t)constrain(p, -(long)STEPPER_MAX_POS_STEPS, (long)STEPPER_MAX_POS_STEPS);
    a.moveMax = maxSps > 0.0f ? min(maxSps, _maxSpeed) : 0.0f;
  }

  // Relative move from the current position (repeats keep adding: a real turn / step command).
  void moveByOne(uint8_t id, long d, float maxSps = 0.0f) {
    if (id > 1) return;
    long steps = constrain(d, -(long)STEPPER_MAX_MOVE_STEPS, (long)STEPPER_MAX_MOVE_STEPS);
    moveToOne(id, (long)StepGen::position(id) + steps, maxSps);
  }

  // IR-menu drive: a relative move capped at the ramp's top speed (1 / minDelay).
  void startRampedDrive(uint8_t id, int direction, unsigned long initialDelayUs, unsigned long minDelayUs, float ivme, long fullSteps) {
    (void)initialDelayUs; (void)ivme; // acceleration now comes from the shared trapezoidal profile
    moveByOne(id, direction >= 0 ? fullSteps : -fullSteps, 1000000.0f / (float)max(minDelayUs, 1UL));
  }
  void stopRampedDrive(uint8_t id) { stopOne(id); }
  void stopAllRamps() { stop(); }

  void disableAllPid() {
    for (int i = 0; i < 2; i++) {
      _pid[i].enabled = false;
      _pid[i].targetSpeed = 0.0f;
      _pid[i].integral = 0.0f;
      _pid[i].lastError = 0.0f;
    }
  }

  bool isMoving() const {
    for (int i = 0; i < 2; i++) {
      if (fabsf(_axis[i].speed) > 0.5f) return true;
      if (_axis[i].posMode && StepGen::position(i) != _axis[i].target) return true;
    }
    return false;
  }

  void update() {
    unsigned long nowUs = micros();
    float dt = min((float)(nowUs - _lastUpdateUs) * 1e-6f, 0.05f); // a stalled loop never jumps speed
    _lastUpdateUs = nowUs;
    updatePid(millis());
    for (uint8_t i = 0; i < 2; i++) driveAxis(i, dt);
  }

  void attachHallEncoder(uint8_t id, HallEncoder* h) { if (id > 1) return; _hall[id] = h; }
  void attachHallEncoders(HallEncoder* h0, HallEncoder* h1) { _hall[0] = h0; _hall[1] = h1; }

  long pos1() const { return StepGen::position(0); }
  long pos2() const { return StepGen::position(1); }
  float currentSpeed() const { return 0.5f * (fabsf(_axis[0].speed) + fabsf(_axis[1].speed)); }

  // Ramped stop (velocity 0, keeps enable).
  void stop() { stopOne(0); stopOne(1); }
  void stopOne(uint8_t id) {
    if (id > 1) return;
    _axis[id].posMode = false;
    _axis[id].cmd = 0.0f;
    _pid[id].targetSpeed = 0.0f;
  }

  // Immediate stop (e-stop / limit switch): no ramp.
  void halt() { haltOne(0); haltOne(1); }
  void haltOne(uint8_t id) {
    if (id > 1) return;
    stopOne(id);
    _axis[id].speed = 0.0f;
    StepGen::halt(id);
  }

  void setEnable(bool en) {
    _enabled = en;
    #if defined(PIN_STEPPER_ENABLE) && PIN_STEPPER_ENABLE >= 0
      bool activeLow = (bool)STEPPER_ENABLE_ACTIVE_LOW;
      digitalWrite(PIN_STEPPER_ENABLE, (activeLow ? !en : en) ? HIGH : LOW);
    #endif
  }

  bool isEnabled() const { return _enabled; }

  void zeroNow() { zeroSet(0, 0); }
  void zeroSet(long p1, long p2) {
    const long p[2] = {p1, p2};
    for (uint8_t i = 0; i < 2; i++) {
      StepGen::setPosition(i, (int32_t)p[i]);
      _axis[i].target = (int32_t)p[i];
    }
  }

  HomeResult homeBoth(long speed = -400, unsigned long timeoutMs = STEPPER_HOME_TIMEOUT_MS) {
    if (PIN_LIMIT1 < 0 && PIN_LIMIT2 < 0) return HOME_NO_LIMITS;
    setEnable(true);
    bool done[2] = {PIN_LIMIT1 < 0, PIN_LIMIT2 < 0};
    for (uint8_t i = 0; i < 2; i++) {
      _axis[i].posMode = false;
      _axis[i].cmd = done[i] ? 0.0f : (float)speed;
    }
    unsigned long startMs = millis();
    while (!(done[0] && done[1])) {
      if ((unsigned long)(millis() - startMs) >= timeoutMs) {
        halt();
        return HOME_TIMEOUT;
      }
      for (uint8_t i = 0; i < 2; i++) {
        if (done[i] || !limitHit(i)) continue;
        haltOne(i);
        StepGen::setPosition(i, 0);
        _axis[i].target = 0;
        done[i] = true;
      }
      update();
#if defined(ARDUINO_ARCH_ESP32)
      esp_task_wdt_reset();
#elif defined(ARDUINO_ARCH_AVR)
      wdt_reset();
#endif
      delay(1);
    }
    return HOME_OK;
  }

  float stepsPerHallPulse(uint8_t id) const {
    float ppr = (_hall[id] && _hall[id]->getPulsesPerRev() > 0)
                  ? (float)_hall[id]->getPulsesPerRev()
                  : ((id == 0) ? (float)HALL_PULSES_PER_REV_0 : (float)HALL_PULSES_PER_REV_1);
    if (ppr <= 0.0f) ppr = 1.0f;
    return STEPPER_STEPS_PER_REV / ppr;
  }

  long hallPulsesToSteps(uint8_t id, long pulses) const {
    return (long)round((double)pulses * (double)stepsPerHallPulse(id));
  }

  void configurePid(uint8_t id, float kp, float ki, float kd) {
    if (id > 1) return;
    _pid[id].kp = kp; _pid[id].ki = ki; _pid[id].kd = kd;
  }

  void enablePid(uint8_t id, bool en) {
    if (id > 1) return;
    _pid[id].enabled = en;
    if (en) {
      if (!isEnabled()) setEnable(true);
      _axis[id].posMode = false;
      resetPidIntegrator(id);
      _lastMovementMs[id] = millis();
      _stalled[id] = false;
    }
  }

  void setTargetSpeed(uint8_t id, float stepsPerSec) {
    if (id > 1) return;
    if (!_pid[id].enabled) resetPidIntegrator(id);
    _pid[id].targetSpeed = constrain(stepsPerSec, -_maxSpeed, _maxSpeed);
    if (!isEnabled()) setEnable(true);
    _axis[id].posMode = false;
    _pid[id].enabled = true;
    _lastMovementMs[id] = millis();
    _stalled[id] = false;
  }

  void stopPid(uint8_t id) { if (id > 1) return; _pid[id].enabled = false; }

  // Pulse-period based (a single pulse per PID interval no longer reads as a speed step).
  float getMeasuredSpeed(uint8_t id) const {
    if (id > 1 || !_hall[id]) return 0.0f;
    return _hall[id]->pulseRateHz() * stepsPerHallPulse(id);
  }

  void getPidGains(uint8_t id, float &kp, float &ki, float &kd) {
    if (id > 1) { kp = ki = kd = 0; return; }
    kp = _pid[id].kp; ki = _pid[id].ki; kd = _pid[id].kd;
  }
  float getPidTarget(uint8_t id) { return (id > 1) ? 0.0f : _pid[id].targetSpeed; }

  bool isStalled(uint8_t id) const { return (id > 1) ? false : _stalled[id]; }
  bool anyStalled() const { return _stalled[0] || _stalled[1]; }
  void clearStall(uint8_t id) {
    if (id > 1) return;
    _stalled[id] = false;
    _lastMovementMs[id] = millis();
    setEnable(true);
  }

  void savePidToEeprom(uint8_t id) {
    if (id > 1) return;
    SentryStorage::saveStepperPid(id, _pid[id].kp, _pid[id].ki, _pid[id].kd);
  }

  bool loadPidFromEeprom(uint8_t id) {
    if (id > 1) return false;
    return SentryStorage::loadStepperPid(id, _pid[id].kp, _pid[id].ki, _pid[id].kd);
  }

  void resetPidIntegrator(uint8_t id) {
    if (id > 1) return;
    _pid[id].integral = 0.0f;
    _pid[id].lastError = 0.0f;
    _pid[id].lastMs = millis();
    _pid[id].lastCount = (_hall[id]) ? _hall[id]->getCount() : 0;
  }

private:
  struct Axis {
    bool posMode{false};
    float cmd{0.0f};    // velocity-mode command (or PID output)
    float speed{0.0f};  // ramped speed handed to the ISR
    int32_t target{0};
    float moveMax{0.0f};
  };

  static float slew(float from, float to, float maxDelta) {
    if (to > from + maxDelta) return from + maxDelta;
    if (to < from - maxDelta) return from - maxDelta;
    return to;
  }

  bool limitHit(uint8_t i) const {
    int pin = (i == 0) ? PIN_LIMIT1 : PIN_LIMIT2;
    return pin >= 0 && digitalRead(pin) == (LIMIT_ACTIVE_LOW ? LOW : HIGH);
  }

  void driveAxis(uint8_t i, float dt) {
    Axis &a = _axis[i];
    float desired, accel;
    if (a.posMode) {
      float d = (float)(a.target - StepGen::position(i));
      float vmax = a.moveMax > 0.0f ? a.moveMax : _maxSpeed;
      desired = (d == 0.0f) ? 0.0f : copysignf(min(vmax, sqrtf(2.0f * _accel * fabsf(d))), d);
      accel = _accel;
    } else {
      desired = constrain(a.cmd, -_maxSpeed, _maxSpeed);
      accel = _velAccel;
    }
    a.speed = slew(a.speed, desired, accel * dt);
    if (fabsf(a.speed) < 0.5f && fabsf(desired) < 0.5f) a.speed = 0.0f;
    StepGen::command(i, a.speed, a.posMode, a.target);
  }

  void updatePid(unsigned long nowMs) {
    for (int i = 0; i < 2; i++) {
      PidState &p = _pid[i];
      if (!p.enabled || !_hall[i]) continue;
      if (!isEnabled()) { p.integral = 0.0f; p.lastError = 0.0f; continue; }
      unsigned long dt = nowMs - p.lastMs;
      if (dt < (unsigned long)STEPPER_PID_INTERVAL_MS) continue;
      unsigned long countNow = _hall[i]->getCount();
      if (countNow - p.lastCount >= (unsigned long)STEPPER_STALL_MIN_PULSES_PER_INTERVAL) {
        _lastMovementMs[i] = nowMs;
        _stalled[i] = false;
      }
      p.lastCount = countNow;
      p.lastMs = nowMs;
      float targetMag = fabsf(p.targetSpeed);
      if (targetMag < 1.0f) {
        p.integral = 0.0f;
        p.lastError = 0.0f;
        _lastMovementMs[i] = nowMs;
        _axis[i].cmd = 0.0f;
        continue;
      }
      float dtSec = (float)dt / 1000.0f;
      float error = targetMag - fabsf(getMeasuredSpeed(i));
      p.integral = constrain(p.integral + error * dtSec, 0.0f, (float)STEPPER_PID_INTEGRAL_LIMIT);
      float derivative = (error - p.lastError) / dtSec;
      p.lastError = error;
      float outMag = constrain(p.kp * error + p.ki * p.integral + p.kd * derivative, 0.0f, (float)STEPPER_PID_MAX_OUTPUT);
      _axis[i].cmd = (p.targetSpeed >= 0.0f) ? outMag : -outMag;
      if ((long)(nowMs - _lastMovementMs[i]) > (long)STEPPER_STALL_TIMEOUT_MS) onStall(i);
    }
  }

  void onStall(int i) {
    _stalled[i] = true;
    _pid[i].enabled = false;
    haltOne((uint8_t)i);
    if (!isMoving()) setEnable(false);
    publishEventLine(String(F("{\"ok\":true,\"event\":\"stall\",\"id\":")) + String(i) + '}');
  }

  Axis _axis[2];
  float _maxSpeed{STEPPER_MAX_SPEED};
  float _accel{STEPPER_ACCEL};
  float _velAccel{STEPPER_VEL_ACCEL};
  unsigned long _lastUpdateUs{0};
  HallEncoder* _hall[2]{nullptr, nullptr};
  bool _enabled{false};

  struct PidState {
    bool enabled{false};
    float kp{STEPPER_PID_KP}, ki{STEPPER_PID_KI}, kd{STEPPER_PID_KD};
    float integral{0.0f};
    float lastError{0.0f};
    unsigned long lastMs{0};
    unsigned long lastCount{0};
    float targetSpeed{0.0f};
  };
  PidState _pid[2];
  bool _stalled[2]{false, false};
  unsigned long _lastMovementMs[2]{0, 0};
};

#endif // ROBOT_STEPPER_PAIR_H
