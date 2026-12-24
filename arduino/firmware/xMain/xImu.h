#ifndef ROBOT_IMU_H
#define ROBOT_IMU_H

#include <Wire.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
#include "xConfig.h"
#include "xProtocol.h"

class Imu {
public:
  bool begin(uint8_t addr = IMU_I2C_ADDR) {
    Protocol::beginWire();
    uint8_t alt = (addr == 0x68) ? 0x69 : 0x68;
    ready = mpu.begin(addr, &Wire);
    _addr = addr;
    if (!ready) {
      ready = mpu.begin(alt, &Wire);
      _addr = alt;
    }
    Protocol::pollWireTimeout();
    if (!ready) return false;
    mpu.setAccelerometerRange(MPU6050_RANGE_8_G);
    mpu.setGyroRange(MPU6050_RANGE_250_DEG);
    mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);
    _fails = 0;
    lastUs = 0; // the blend restarts from the accelerometer
    return true;
  }

  // False = the attitude must not be used (never found, or IMU_FAIL_LIMIT reads in a row failed).
  bool isReady() const { return ready; }

  // Re-detect a lost or missing IMU. Blocks ~0.2 s when one answers, so call it at standstill.
  void retry(unsigned long now) {
    if (ready || (unsigned long)(now - _lastRetryMs) < IMU_RETRY_MS) return;
    _lastRetryMs = now;
    if (Protocol::i2cProbe(0x68) || Protocol::i2cProbe(0x69)) begin(IMU_I2C_ADDR);
  }

  void read() {
    if (!ready) return;
    if (!sample()) return;

    // Tilt from gravity: pitch = atan2(ax, ..), roll = atan2(ay, ..).
    const float toDeg = 180.0f / PI;
    float accPitch = atan2f(accX, sqrtf(accY * accY + accZ * accZ)) * toDeg;
    float accRoll  = atan2f(accY, sqrtf(accX * accX + accZ * accZ)) * toDeg;
    unsigned long now = micros();
    float dt = lastUs ? (now - lastUs) / 1000000.0f : 0.0f;
    lastUs = now;
    if (IMU_USE_COMPLEMENTARY && dt > 0.0f && dt < 0.5f) {
      // gyro is rad/s: pitch falls with +gyroY, roll grows with +gyroX.
      pitch = blend(pitch - gyroY * toDeg * dt, accPitch);
      roll  = blend(roll  + gyroX * toDeg * dt, accRoll);
    } else {
      pitch = accPitch;
      roll  = accRoll;
    }
    feedCalibration(accPitch, accRoll);
  }
  float getPitch() const { return pitch - offPitch; }
  float getRoll()  const { return roll  - offRoll; }

  float getAccX() const { return accX; }
  float getAccY() const { return accY; }
  float getAccZ() const { return accZ; }
  float getGyroX() const { return gyroX; }
  float getGyroY() const { return gyroY; }
  float getGyroZ() const { return gyroZ; }
  float getTempC() const { return tempC; }

  // "This is level": averages the next IMU_CAL_SAMPLES reads (~1 s) without blocking the loop.
  enum CalState : uint8_t { CAL_IDLE = 0, CAL_RUNNING, CAL_DONE, CAL_MOVED };
  bool startLevelCalibration() {
    if (!ready) return false;
    _calN = 0;
    _calP = _calR = 0.0f;
    _calMinP = _calMinR = 1000.0f;
    _calMaxP = _calMaxR = -1000.0f;
    _cal = CAL_RUNNING;
    return true;
  }
  CalState calState() const { return ready || _cal != CAL_RUNNING ? _cal : CAL_MOVED; }
  float calProgress() const { return (float)_calN / IMU_CAL_SAMPLES; }
  void ackCalibration() { _cal = CAL_IDLE; }

  void setOffsets(float p, float r) { offPitch = p; offRoll = r; }
  void getOffsets(float &p, float &r) const { p = offPitch; r = offRoll; }

private:
  static float blend(float gyro, float acc) { return IMU_COMP_ALPHA * gyro + (1.0f - IMU_COMP_ALPHA) * acc; }

  // One 14-byte burst (accel, temperature, gyro). The Adafruit getEvent() is not used here: it
  // ignores bus errors and then converts an uninitialised buffer into a random attitude.
  bool sample() {
    uint8_t b[14];
    if (!readBurst(b)) return fail();
    int16_t raw[7];
    for (uint8_t i = 0; i < 7; ++i) raw[i] = (int16_t)((b[2 * i] << 8) | b[2 * i + 1]);
    if (raw[0] == 0 && raw[1] == 0 && raw[2] == 0) return fail(); // reset by a supply dip: asleep, all zero
    const float accScale = SENSORS_GRAVITY_STANDARD / 4096.0f;    // MPU6050_RANGE_8_G
    const float gyroScale = SENSORS_DPS_TO_RADS / 131.0f;         // MPU6050_RANGE_250_DEG
    accX = raw[0] * accScale; accY = raw[1] * accScale; accZ = raw[2] * accScale;
    tempC = raw[3] / 340.0f + 36.53f;
    gyroX = raw[4] * gyroScale; gyroY = raw[5] * gyroScale; gyroZ = raw[6] * gyroScale;
    _fails = 0;
    return true;
  }

  bool readBurst(uint8_t *b) {
    Wire.beginTransmission(_addr);
    Wire.write((uint8_t)MPU6050_ACCEL_OUT);
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom((int)_addr, 14) != 14) return false;
    for (uint8_t i = 0; i < 14; ++i) b[i] = (uint8_t)Wire.read();
    return true;
  }

  bool fail() {
    Protocol::pollWireTimeout();
    Protocol::recordI2cError();
    if (++_fails >= IMU_FAIL_LIMIT) {
      ready = false; // a frozen angle must not keep steering the balance loop
      SERIAL_IO.println(F("{\"warn\":\"imu_lost\"}"));
    }
    return false;
  }

  void feedCalibration(float p, float r) {
    if (_cal != CAL_RUNNING) return;
    _calP += p;
    _calR += r;
    _calMinP = min(_calMinP, p); _calMaxP = max(_calMaxP, p);
    _calMinR = min(_calMinR, r); _calMaxR = max(_calMaxR, r);
    if (++_calN < IMU_CAL_SAMPLES) return;
    bool moved = (_calMaxP - _calMinP) > IMU_CAL_MAX_SPREAD_DEG || (_calMaxR - _calMinR) > IMU_CAL_MAX_SPREAD_DEG;
    if (!moved) setOffsets(_calP / _calN, _calR / _calN);
    _cal = moved ? CAL_MOVED : CAL_DONE;
  }

  Adafruit_MPU6050 mpu;
  bool ready{false};
  uint8_t _addr{IMU_I2C_ADDR};
  uint8_t _fails{0};
  unsigned long _lastRetryMs{0};
  float pitch{0}, roll{0};
  float offPitch{0}, offRoll{0};
  float accX{0}, accY{0}, accZ{0};
  float gyroX{0}, gyroY{0}, gyroZ{0};
  float tempC{0};
  unsigned long lastUs{0};
  CalState _cal{CAL_IDLE};
  uint8_t _calN{0};
  float _calP{0}, _calR{0};
  float _calMinP{0}, _calMaxP{0}, _calMinR{0}, _calMaxR{0};
};

#endif // ROBOT_IMU_H
