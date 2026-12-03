#ifndef ROBOT_ROBOT_H
#define ROBOT_ROBOT_H

#include <Arduino.h>
#include <math.h>
#include "xConfig.h"
#include "xProtocol.h"
#include "xImu.h"
#include "actuators/xServoBus.h"
#include "actuators/xStepperPair.h"

enum RobotMode { MODE_HEAD_TRACK, MODE_SKATE };

class Robot {
public:
  void begin() {
    Protocol::beginWire();

    // Attach servos (pan, tilt, ear1, ear2) from default POSE_STAND
    int8_t pins[SERVO_COUNT_TOTAL] = {PIN_PAN, PIN_TILT, PIN_PI_SERVO_1, PIN_PI_SERVO_2};
    servos.attachAllProgmem(pins, POSE_STAND);
    servos.setSpeed(SPEED_DEG_PER_S);

    // Steppers start safely disabled until motion or estop_clear arms them
    steppers.begin();
    imu.begin(IMU_I2C_ADDR);

    _estopped = false;
    _driveActive = false;
    mode = MODE_HEAD_TRACK;
    skateKp = SKATE_KP;
    skateKi = SKATE_KI;
    skateKd = SKATE_KD;
    skateSpeedLimit = SKATE_SPEED_LIMIT;
    resetSkatePidState();
  }

  void update() {
    servos.update();
    if (!_estopped && mode == MODE_SKATE && _driveActive) {
      unsigned long nowMs = millis();
      float dt = (_lastSkateMs > 0) ? ((float)(nowMs - _lastSkateMs) / 1000.0f) : 0.0f;
      _lastSkateMs = nowMs;

      float bal = 0.0f;
      if (imu.isReady()) {
        float pitch = imu.getPitch();
        float deadbandPitch = (fabs(pitch) > 2.0f) ? pitch : 0.0f;
        if (deadbandPitch == 0.0f) {
          _skateIntegral *= 0.85f;
        } else if (dt > 0.0f && dt < 0.25f) {
          _skateIntegral = constrain(_skateIntegral + deadbandPitch * dt, -SKATE_INTEGRAL_LIMIT, SKATE_INTEGRAL_LIMIT);
        }
        float dPitch = (dt > 0.001f && dt < 0.25f) ? ((pitch - _lastSkatePitch) / dt) : 0.0f;
        _lastSkatePitch = pitch;
        bal = skateKp * deadbandPitch + skateKi * _skateIntegral - skateKd * dPitch;
      }

      if (!steppers.isEnabled()) {
        steppers.setEnable(true);
      }
      float spd = constrain(driveCmd + bal, -skateSpeedLimit, skateSpeedLimit);
      steppers.setSpeed(spd, spd);
    } else {
      resetSkatePidState();
    }
    steppers.update();
  }

  void head(float tilt, float pan) {
    servos.write(0, constrain(pan,  PAN_MIN,  PAN_MAX));
    servos.write(1, constrain(tilt, TILT_MIN, TILT_MAX));
  }

  void calibrateNeutral() { servos.writePoseProgmem(POSE_STAND); }

  RobotMode getMode() const { return mode; }
  bool isEstopped() const { return _estopped; }
  bool isDriving() const { return !_estopped && ((mode == MODE_SKATE && _driveActive) || steppers.isMoving()); }

  void estop() {
    _estopped = true;
    _driveActive = false;
    driveCmd = 0.0f;
    resetSkatePidState();
    servos.detachAll();
    steppers.stop();
    steppers.stopAllRamps();
    steppers.disableAllPid();
    steppers.setEnable(false);
  }

  void clearEstop() {
    _estopped = false;
    _driveActive = false;
    driveCmd = 0.0f;
    resetSkatePidState();
    steppers.setEnable(true);
    servos.reattachAll();
  }

  void setSkateGains(float kp, float ki, float kd) { skateKp = kp; skateKi = ki; skateKd = kd; }
  void setSkateSpeedLimit(float lim) { if (lim > 0.0f) skateSpeedLimit = lim; }
  void setServoSpeed(float dps) { servos.setSpeed(dps); }

  void getSkateGains(float &kp, float &ki, float &kd) const { kp = skateKp; ki = skateKi; kd = skateKd; }
  float getSkateSpeedLimit() const { return skateSpeedLimit; }

  void writeServoLimited(int index, float deg) {
    float d = deg;
    switch (index) {
      case 0: d = constrain(d, PAN_MIN,  PAN_MAX);  break;
      case 1: d = constrain(d, TILT_MIN, TILT_MAX); break;
      default: break;
    }
    servos.write(index, d);
  }
  void writePoseLimited(const uint8_t pose[SERVO_COUNT_TOTAL]) {
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) writeServoLimited(i, pose[i]);
  }

  void setModeStand() {
    mode = MODE_HEAD_TRACK;
    _driveActive = false;
    driveCmd = 0.0f;
    resetSkatePidState();
  }
  void setModeSit() { mode = MODE_SKATE; }

  Imu imu;
  ServoBus servos;
  StepperPair steppers;
  float driveCmd = 0;

  void setDriveCmd(float v) {
    if (_estopped) return;
    driveCmd = constrain(v, -skateSpeedLimit, skateSpeedLimit);
    if (fabs(driveCmd) > 0.1f) {
      _driveActive = true;
      if (!steppers.isEnabled()) steppers.setEnable(true);
    } else {
      _driveActive = false;
      resetSkatePidState();
      if (!_estopped && mode == MODE_SKATE) steppers.stop();
    }
  }
  float getDriveCmd() const { return driveCmd; }

private:
  void resetSkatePidState() {
    _skateIntegral = 0.0f;
    _lastSkatePitch = imu.isReady() ? imu.getPitch() : 0.0f;
    _lastSkateMs = 0;
  }

  bool _estopped{false};
  bool _driveActive{false};
  RobotMode mode{MODE_HEAD_TRACK};
  float skateKp{SKATE_KP}, skateKi{SKATE_KI}, skateKd{SKATE_KD};
  float skateSpeedLimit{SKATE_SPEED_LIMIT};
  float _skateIntegral{0.0f};
  float _lastSkatePitch{0.0f};
  unsigned long _lastSkateMs{0};
};

#endif // ROBOT_ROBOT_H
