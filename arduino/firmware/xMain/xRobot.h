#ifndef ROBOT_ROBOT_H
#define ROBOT_ROBOT_H

#include <Arduino.h>
#include <math.h>
#include "xConfig.h"
#include "app/xSettings.h"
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
    checkDriveDeadman();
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
      steppers.setSpeed(limitSkate(driveCmd + bal + _turnCmd), limitSkate(driveCmd + bal - _turnCmd));
    } else {
      resetSkatePidState();
    }
    steppers.update();
  }

  void head(float tilt, float pan) {
    servos.write(0, limitPan(pan));
    servos.write(1, limitTilt(tilt));
  }

  // Head limits are user settings (defaults PAN_MIN.. / TILT_MIN.. in xConfig.h).
  static float limitPan(float d) { return constrain(d, g_settings.get(SET_PAN_LO), g_settings.get(SET_PAN_HI)); }
  static float limitTilt(float d) { return constrain(d, g_settings.get(SET_TILT_LO), g_settings.get(SET_TILT_HI)); }

  void calibrateNeutral() { servos.writePoseProgmem(POSE_STAND); }

  RobotMode getMode() const { return mode; }
  bool isEstopped() const { return _estopped; }
  bool isDriving() const { return !_estopped && ((mode == MODE_SKATE && _driveActive) || steppers.isMoving()); }

  void estop() {
    _estopped = true;
    clearDrive();
    servos.detachAll();
    steppers.halt(); // immediate, no ramp
    steppers.disableAllPid();
    steppers.setEnable(false);
  }

  // Ramped stop of every wheel motion (drive 0 / "stop"): not an e-stop, nothing latches.
  void stopMotion() {
    clearDrive();
    steppers.stop();
  }

  // Relative wheel move (turn in place = opposite signs). Cancels skate drive so it cannot
  // override the move; repeats keep adding steps.
  bool moveRelative(long left, long right, float maxSps) {
    if (_estopped) return false;
    clearDrive();
    steppers.moveByOne(0, left, maxSps);
    steppers.moveByOne(1, right, maxSps);
    return true;
  }

  void clearEstop() {
    _estopped = false;
    clearDrive();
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
      case 0: d = limitPan(d);  break;
      case 1: d = limitTilt(d); break;
      default: break;
    }
    servos.write(index, d);
  }
  void writePoseLimited(const uint8_t pose[SERVO_COUNT_TOTAL]) {
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) writeServoLimited(i, pose[i]);
  }

  void setModeStand() {
    if (mode == MODE_SKATE && _driveActive) steppers.stop(); // standing up never leaves the wheels running
    mode = MODE_HEAD_TRACK;
    clearDrive();
  }
  void setModeSit() { mode = MODE_SKATE; }

  Imu imu;
  ServoBus servos;
  StepperPair steppers;
  float driveCmd = 0;

  // Skate drive: v = both wheels, turn > 0 = right (left wheel faster). ttlMs > 0 arms the dead-man:
  // the wheels stop unless the command is repeated within that time.
  void setDriveCmd(float v, float turn = 0.0f, unsigned long ttlMs = 0) {
    if (_estopped) return;
    if (mode != MODE_SKATE) { clearDrive(); return; } // nothing may latch while standing
    float cmd = limitSkate(v), t = limitSkate(turn);
    if (fabsf(cmd) <= 0.1f && fabsf(t) <= 0.1f) { stopMotion(); return; }
    driveCmd = cmd;
    _turnCmd = t;
    _driveActive = true;
    _driveTtlMs = ttlMs;
    _driveSetMs = millis();
    if (!steppers.isEnabled()) steppers.setEnable(true);
  }
  float getDriveCmd() const { return driveCmd; }
  float getTurnCmd() const { return _turnCmd; }
  // True once after the dead-man stopped the wheels.
  bool takeDriveTimeout() { bool t = _driveTimedOut; _driveTimedOut = false; return t; }

private:
  float limitSkate(float v) const { return constrain(v, -skateSpeedLimit, skateSpeedLimit); }

  void clearDrive() {
    _driveActive = false;
    driveCmd = 0.0f;
    _turnCmd = 0.0f;
    _driveTtlMs = 0;
    resetSkatePidState();
  }

  void checkDriveDeadman() {
    if (!_driveActive || _driveTtlMs == 0) return;
    if ((unsigned long)(millis() - _driveSetMs) < _driveTtlMs) return;
    stopMotion();
    _driveTimedOut = true;
  }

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
  float _turnCmd{0.0f};
  unsigned long _driveTtlMs{0};
  unsigned long _driveSetMs{0};
  bool _driveTimedOut{false};
  unsigned long _lastSkateMs{0};
};

#endif // ROBOT_ROBOT_H
