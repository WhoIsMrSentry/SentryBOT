#ifndef ROBOT_STEPPER_PAIR_H
#define ROBOT_STEPPER_PAIR_H

#include <Arduino.h>
#include <AccelStepper.h>
#if defined(ARDUINO_ARCH_ESP32)
#include <esp_task_wdt.h>
#elif defined(ARDUINO_ARCH_AVR)
#include <avr/wdt.h>
#endif
#include "../xConfig.h"
#include "../xNvsStorage.h"
#include "../peripherals/xHallEncoder.h"

class StepperPair {
public:
  enum HomeResult : uint8_t { HOME_OK = 0, HOME_NO_LIMITS = 1, HOME_TIMEOUT = 2 };

  void begin() {
    s1 = AccelStepper(AccelStepper::DRIVER, PIN_STEPPER1_STEP, PIN_STEPPER1_DIR);
    s2 = AccelStepper(AccelStepper::DRIVER, PIN_STEPPER2_STEP, PIN_STEPPER2_DIR);
    // 240 MHz ESP32-S3 digitalWrite is ~0.15us; enforce >=5us STEP high time for DRV8825/TMC/TB6600
    s1.setMinPulseWidth(5); s2.setMinPulseWidth(5);
    s1.setMaxSpeed(2000); s1.setAcceleration(1000);
    s2.setMaxSpeed(2000); s2.setAcceleration(1000);
    mode1 = MODE_POS; mode2 = MODE_POS;

    if (PIN_LIMIT1 >= 0) { pinMode(PIN_LIMIT1, LIMIT_ACTIVE_LOW ? INPUT_PULLUP : INPUT); }
    if (PIN_LIMIT2 >= 0) { pinMode(PIN_LIMIT2, LIMIT_ACTIVE_LOW ? INPUT_PULLUP : INPUT); }

    pinMode(PIN_STEPPER1_STEP, OUTPUT);
    pinMode(PIN_STEPPER1_DIR, OUTPUT);
    pinMode(PIN_STEPPER2_STEP, OUTPUT);
    pinMode(PIN_STEPPER2_DIR, OUTPUT);

    #if defined(PIN_STEPPER_ENABLE) && PIN_STEPPER_ENABLE >= 0
      pinMode(PIN_STEPPER_ENABLE, OUTPUT);
      // Boot safely disabled until motion or explicit arming avoids coil heating & resets
      setEnable(false);
    #endif

    for (int i = 0; i < 2; i++) {
      _pid[i].lastMs = millis();
      _pid[i].lastCount = 0;
      _lastMovementMs[i] = millis();
    }
  }

  void setMaxSpeed(float v) { s1.setMaxSpeed(v); s2.setMaxSpeed(v); }
  void setAcceleration(float a) { s1.setAcceleration(a); s2.setAcceleration(a); }

  void moveTo(long p1, long p2) { mode1 = MODE_POS; mode2 = MODE_POS; setEnable(true); s1.moveTo(p1); s2.moveTo(p2); }
  void moveBy(long d1, long d2) { mode1 = MODE_POS; mode2 = MODE_POS; setEnable(true); s1.move(d1); s2.move(d2); }

  void setSpeed(float v1, float v2) {
    mode1 = MODE_VEL; mode2 = MODE_VEL;
    if (fabs(v1) > 0.1f || fabs(v2) > 0.1f) {
      if (!isEnabled()) setEnable(true);
    }
    if (_pid[0].enabled && _hall[0]) { _pid[0].targetSpeed = v1; }
    else { s1.setSpeed(v1); }
    if (_pid[1].enabled && _hall[1]) { _pid[1].targetSpeed = v2; }
    else { s2.setSpeed(v2); }
  }

  void setModeOne(uint8_t id, bool vel) {
    if (id == 0) mode1 = vel ? MODE_VEL : MODE_POS;
    else mode2 = vel ? MODE_VEL : MODE_POS;
  }
  void setSpeedOne(uint8_t id, float v) {
    if (fabs(v) > 0.1f && !isEnabled()) setEnable(true);
    if (id == 0) {
      mode1 = MODE_VEL;
      if (_pid[0].enabled && _hall[0]) _pid[0].targetSpeed = v;
      else s1.setSpeed(v);
    } else {
      mode2 = MODE_VEL;
      if (_pid[1].enabled && _hall[1]) _pid[1].targetSpeed = v;
      else s2.setSpeed(v);
    }
  }
  void moveToOne(uint8_t id, long p) {
    if (!isEnabled()) setEnable(true);
    if (id == 0) { mode1 = MODE_POS; s1.moveTo(p); }
    else { mode2 = MODE_POS; s2.moveTo(p); }
  }
  void moveByOne(uint8_t id, long d) {
    if (!isEnabled()) setEnable(true);
    if (id == 0) { mode1 = MODE_POS; s1.move(d); }
    else { mode2 = MODE_POS; s2.move(d); }
  }

  void startRampedDrive(uint8_t id, int direction, unsigned long initialDelayUs, unsigned long minDelayUs, float ivme, long fullSteps) {
    if (id > 1) return;
    if (!isEnabled()) setEnable(true);
    Ramp &r = ramps[id];
    r.active = true;
    r.dir = (direction >= 0) ? HIGH : LOW;
    r.currentDelay = (float)initialDelayUs;
    r.minDelay = (float)minDelayUs;
    r.ivme = ivme;
    r.remainingFullSteps = fullSteps;
    r.stepState = false;
    r.nextToggleMicros = micros() + (unsigned long)r.currentDelay;
    if (id == 0) digitalWrite(PIN_STEPPER1_DIR, r.dir);
    else digitalWrite(PIN_STEPPER2_DIR, r.dir);
    if (id == 0) { mode1 = MODE_POS; s1.setSpeed(0); }
    else { mode2 = MODE_POS; s2.setSpeed(0); }
  }

  void stopRampedDrive(uint8_t id) { if (id > 1) return; ramps[id].active = false; }
  void stopAllRamps() { ramps[0].active = false; ramps[1].active = false; }

  void disableAllPid() {
    for (int i = 0; i < 2; i++) {
      _pid[i].enabled = false;
      _pid[i].targetSpeed = 0.0f;
      _pid[i].integral = 0.0f;
      _pid[i].lastError = 0.0f;
    }
  }

  bool isMoving() const {
    return ramps[0].active || ramps[1].active ||
           (mode1 == MODE_VEL ? fabs(s1.speed()) > 0.5f : s1.distanceToGo() != 0) ||
           (mode2 == MODE_VEL ? fabs(s2.speed()) > 0.5f : s2.distanceToGo() != 0);
  }

  void update() {
    unsigned long now = micros();
    for (int i = 0; i < 2; i++) {
      Ramp &r = ramps[i];
      if (!r.active) continue;
      if ((long)(now - r.nextToggleMicros) >= 0) {
        int stepPin = (i == 0) ? PIN_STEPPER1_STEP : PIN_STEPPER2_STEP;
        digitalWrite(stepPin, r.stepState ? LOW : HIGH);
        r.stepState = !r.stepState;
        if (!r.stepState) {
          if (r.remainingFullSteps > 0) r.remainingFullSteps--;
        }
        if (r.currentDelay > r.minDelay) {
          r.currentDelay *= r.ivme;
          if (r.currentDelay < r.minDelay) r.currentDelay = r.minDelay;
        } else if (r.remainingFullSteps <= 0) {
          r.active = false;
        }
        r.nextToggleMicros = micros() + (unsigned long)r.currentDelay;
      }
    }

    if (!ramps[0].active) { if (mode1 == MODE_VEL) s1.runSpeed(); else s1.run(); }
    if (!ramps[1].active) { if (mode2 == MODE_VEL) s2.runSpeed(); else s2.run(); }

    for (int i = 0; i < 2; i++) {
      if (_hall[i]) _hall[i]->update();
    }

    unsigned long nowMs = millis();
    for (int i = 0; i < 2; i++) {
      if (!_pid[i].enabled) continue;
      if (!_hall[i]) continue;
      if (!isEnabled()) {
        _pid[i].integral = 0.0f;
        _pid[i].lastError = 0.0f;
        continue;
      }
      unsigned long dt = nowMs - _pid[i].lastMs;
      if (dt < (unsigned long)STEPPER_PID_INTERVAL_MS) continue;
      unsigned long countNow = _hall[i]->getCount();
      unsigned long dCount = countNow - _pid[i].lastCount;
      if (dCount >= (unsigned long)STEPPER_STALL_MIN_PULSES_PER_INTERVAL) {
        _lastMovementMs[i] = nowMs;
        _stalled[i] = false;
      }
      float pulsesPerSec = (dt > 0) ? (((float)dCount) * 1000.0f / (float)dt) : 0.0f;
      float measuredMag = pulsesPerSec * stepsPerHallPulse(i);
      float targetMag = fabs(_pid[i].targetSpeed);

      if (targetMag < 1.0f) {
        _pid[i].integral = 0.0f;
        _pid[i].lastError = 0.0f;
        _pid[i].lastCount = countNow;
        _pid[i].lastMs = nowMs;
        _lastMovementMs[i] = nowMs;
        if (!ramps[i].active) {
          if (i == 0) s1.setSpeed(0.0f); else s2.setSpeed(0.0f);
        }
        continue;
      }

      float error = targetMag - measuredMag;
      float dtSec = (float)dt / 1000.0f;
      _pid[i].integral += error * dtSec;
      if (_pid[i].integral > STEPPER_PID_INTEGRAL_LIMIT) _pid[i].integral = STEPPER_PID_INTEGRAL_LIMIT;
      if (_pid[i].integral < 0.0f) _pid[i].integral = 0.0f;
      float derivative = (dtSec > 0.0f) ? ((error - _pid[i].lastError) / dtSec) : 0.0f;

      float outMag = _pid[i].kp * error + _pid[i].ki * _pid[i].integral + _pid[i].kd * derivative;
      outMag = constrain(outMag, 0.0f, (float)STEPPER_PID_MAX_OUTPUT);
      float signedOut = (_pid[i].targetSpeed >= 0.0f) ? outMag : -outMag;

      if (!ramps[i].active) {
        if (i == 0) s1.setSpeed(signedOut); else s2.setSpeed(signedOut);
      }

      _pid[i].lastError = error;
      _pid[i].lastCount = countNow;
      _pid[i].lastMs = nowMs;

      if ((long)(nowMs - _lastMovementMs[i]) > (long)STEPPER_STALL_TIMEOUT_MS) {
        _stalled[i] = true;
        _pid[i].enabled = false;
        if (!ramps[0].active && !ramps[1].active) { setEnable(false); }
        if (i == 0) s1.setSpeed(0); else s2.setSpeed(0);
        SERIAL_IO.print(F("{\"ok\":true,\"event\":\"stall\",\"id\":"));
        SERIAL_IO.print(i);
        SERIAL_IO.println('}');
      }
    }
  }

  void attachHallEncoder(uint8_t id, HallEncoder* h) { if (id > 1) return; _hall[id] = h; }
  void attachHallEncoders(HallEncoder* h0, HallEncoder* h1) { _hall[0] = h0; _hall[1] = h1; }

  long pos1() const { return s1.currentPosition(); }
  long pos2() const { return s2.currentPosition(); }
  float currentSpeed() const { return 0.5f * (fabs(s1.speed()) + fabs(s2.speed())); }

  void stop() {
    mode1 = MODE_VEL; mode2 = MODE_VEL;
    s1.setSpeed(0); s2.setSpeed(0);
  }

  void setEnable(bool en) {
    _enabled = en;
    #if defined(PIN_STEPPER_ENABLE) && PIN_STEPPER_ENABLE >= 0
      bool activeLow = (bool)STEPPER_ENABLE_ACTIVE_LOW;
      digitalWrite(PIN_STEPPER_ENABLE, (activeLow ? !en : en) ? HIGH : LOW);
    #endif
  }

  bool isEnabled() const { return _enabled; }

  void zeroNow() { s1.setCurrentPosition(0); s2.setCurrentPosition(0); }
  void zeroSet(long p1, long p2) { s1.setCurrentPosition(p1); s2.setCurrentPosition(p2); }

  HomeResult homeBoth(long speed = -400, unsigned long timeoutMs = STEPPER_HOME_TIMEOUT_MS) {
    if (PIN_LIMIT1 < 0 && PIN_LIMIT2 < 0) return HOME_NO_LIMITS;
    setEnable(true);
    s1.setSpeed((float)speed); s2.setSpeed((float)speed);
    mode1 = MODE_VEL; mode2 = MODE_VEL;
    unsigned long startMs = millis();
    while (true) {
      if ((unsigned long)(millis() - startMs) >= timeoutMs) {
        stop();
        return HOME_TIMEOUT;
      }
      if (PIN_LIMIT1 >= 0 && digitalRead(PIN_LIMIT1) == (LIMIT_ACTIVE_LOW ? LOW : HIGH)) { s1.setSpeed(0); s1.setCurrentPosition(0); }
      if (PIN_LIMIT2 >= 0 && digitalRead(PIN_LIMIT2) == (LIMIT_ACTIVE_LOW ? LOW : HIGH)) { s2.setSpeed(0); s2.setCurrentPosition(0); }
      if ((PIN_LIMIT1 < 0 || s1.speed() == 0) && (PIN_LIMIT2 < 0 || s2.speed() == 0)) break;
      s1.runSpeed(); s2.runSpeed();
#if defined(ARDUINO_ARCH_ESP32)
      esp_task_wdt_reset();
      delay(1);
#elif defined(ARDUINO_ARCH_AVR)
      wdt_reset();
      delay(1);
#else
      delay(1);
#endif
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
      _pid[id].lastMs = millis();
      _pid[id].lastCount = (_hall[id]) ? _hall[id]->getCount() : 0;
      _pid[id].integral = 0;
      _pid[id].lastError = 0;
      _lastMovementMs[id] = millis();
      _stalled[id] = false;
    }
  }

  void setTargetSpeed(uint8_t id, float stepsPerSec) {
    if (id > 1) return;
    bool wasEnabled = _pid[id].enabled;
    _pid[id].targetSpeed = stepsPerSec;
    if (!wasEnabled) {
      _pid[id].lastMs = millis();
      _pid[id].lastCount = (_hall[id]) ? _hall[id]->getCount() : 0;
      _pid[id].integral = 0.0f;
      _pid[id].lastError = 0.0f;
    }
    if (!isEnabled()) setEnable(true);
    _pid[id].enabled = true;
    _lastMovementMs[id] = millis();
    _stalled[id] = false;
  }

  void stopPid(uint8_t id) { if (id > 1) return; _pid[id].enabled = false; }

  float getMeasuredSpeed(uint8_t id) {
    if (id > 1 || !_hall[id]) return 0.0f;
    unsigned long now = millis();
    unsigned long cnt = _hall[id]->getCount();
    unsigned long dt = (now - _pid[id].lastMs);
    if (dt == 0) return 0.0f;
    unsigned long dcnt = (cnt - _pid[id].lastCount);
    return ((float)dcnt * 1000.0f / (float)dt) * stepsPerHallPulse(id);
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
  // mutable: AccelStepper::speed()/distanceToGo()/currentPosition() omit const in AccelStepper v1.x
  mutable AccelStepper s1{AccelStepper::DRIVER, PIN_STEPPER1_STEP, PIN_STEPPER1_DIR};
  mutable AccelStepper s2{AccelStepper::DRIVER, PIN_STEPPER2_STEP, PIN_STEPPER2_DIR};
  enum Mode { MODE_POS, MODE_VEL };
  Mode mode1{MODE_POS}, mode2{MODE_POS};
  struct Ramp {
    bool active{false};
    int dir{HIGH};
    unsigned long nextToggleMicros{0};
    float currentDelay{0.0f};
    float minDelay{0.0f};
    float ivme{0.995f};
    long remainingFullSteps{0};
    bool stepState{false};
  };
  Ramp ramps[2];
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
