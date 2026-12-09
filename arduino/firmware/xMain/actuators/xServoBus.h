#ifndef ROBOT_SERVO_BUS_H
#define ROBOT_SERVO_BUS_H

#include <Arduino.h>
#include <math.h>
#include "../xConfig.h"
#include "../xProtocol.h"
#if SERVO_USE_PCA9685
#define SERVO_NATIVE_ESP32_LEDC 0
#include <Wire.h>
#elif defined(ARDUINO_ARCH_ESP32) && defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
#define SERVO_NATIVE_ESP32_LEDC 1
#elif defined(ARDUINO_ARCH_ESP32)
#define SERVO_NATIVE_ESP32_LEDC 0
#include <ESP32Servo.h>
#else
#define SERVO_NATIVE_ESP32_LEDC 0
#include <Servo.h>
#endif

#if defined(ARDUINO_ARCH_AVR)
#include <avr/pgmspace.h>
#endif

class ServoBus {
public:
  void attachAll(const int8_t pins[SERVO_COUNT_TOTAL], const uint8_t initDeg[SERVO_COUNT_TOTAL]) {
    attachAllImpl(pins, initDeg, false);
  }

  void attachAllProgmem(const int8_t pins[SERVO_COUNT_TOTAL], const uint8_t initDegProgmem[SERVO_COUNT_TOTAL]) {
    attachAllImpl(pins, initDegProgmem, true);
  }

  void setSpeed(float degPerSec) {
    if (degPerSec > 0.0f) {
      speed = degPerSec;
      _hasSavedSpeed = false;
    }
  }

  void setTemporarySpeed(float degPerSec) {
    if (degPerSec <= 0.0f) return;
    if (!_hasSavedSpeed) _savedSpeed = speed;
    _hasSavedSpeed = true;
    speed = degPerSec;
  }

  float getSpeed() const { return speed; }

  void write(int index, float deg) {
    if (index < 0 || index >= SERVO_COUNT_TOTAL) return;
    targets[index] = constrain(deg, 0.0f, 180.0f);
  }

  void writePose(const uint8_t pose[SERVO_COUNT_TOTAL]) {
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) targets[i] = constrain((float)pose[i], 0.0f, 180.0f);
  }

  void writePoseProgmem(const uint8_t pose[SERVO_COUNT_TOTAL]) {
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) targets[i] = constrain((float)readPoseByteProgmem(pose, i), 0.0f, 180.0f);
  }

  void update() {
    unsigned long now = millis();
    if (_estopped) {
      lastUpdate = now;
      return;
    }
#if SERVO_USE_PCA9685
    if (!driverOk()) {
      beginDriver();
      if (driverOk()) {
        for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
          int d = (int)currents[i];
          rawWrite(i, d);
          _lastWritten[i] = d;
        }
      }
    }
#endif
    float dt = (now - lastUpdate) / 1000.0f;
    if (dt <= 0.0f) return;
    lastUpdate = now;
    float step = speed * dt;
    bool allSettled = true;
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      float cur = currents[i];
      float tgt = targets[i];
      float diff = tgt - cur;
      if (fabs(diff) < 0.5f) {
        currents[i] = tgt;
      } else {
        allSettled = false;
        float delta = constrain(diff, -step, step);
        cur += delta;
        currents[i] = cur;
      }
      int outDeg = (int)currents[i];
      if (hasValidPin(i) && outDeg != _lastWritten[i]) {
        rawWrite(i, outDeg);
        _lastWritten[i] = outDeg;
      }
    }
    if (allSettled && _hasSavedSpeed) {
      speed = _savedSpeed;
      _hasSavedSpeed = false;
    }
  }

  float get(int index) const { return (index >= 0 && index < SERVO_COUNT_TOTAL) ? currents[index] : 0.0f; }
  float getTarget(int index) const { return (index >= 0 && index < SERVO_COUNT_TOTAL) ? targets[index] : 0.0f; }
  bool isEstopped() const { return _estopped; }

  bool attached(int index) const {
    if (!hasValidPin(index)) return false;
#if SERVO_USE_PCA9685
    return driverReady && driverPresent;
#elif SERVO_NATIVE_ESP32_LEDC
    return ledcAttached[index];
#else
    return servos[index].attached();
#endif
  }

  bool driverOk() const {
#if SERVO_USE_PCA9685
    return driverReady && driverPresent;
#elif SERVO_NATIVE_ESP32_LEDC
    return nativeReady;
#else
    return true;
#endif
  }

  void detachAll() {
    _estopped = true;
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) _lastWritten[i] = -1;
#if SERVO_USE_PCA9685
    if (!driverOk()) return;
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      if (hasValidPin(i)) channelFullOff((uint8_t)pinMap[i]);
    }
#elif SERVO_NATIVE_ESP32_LEDC
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) detachNativePin(i);
#else
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      if (hasValidPin(i) && servos[i].attached()) servos[i].detach();
    }
#endif
  }

  void reattachAll() {
    _estopped = false;
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) _lastWritten[i] = -1;
#if SERVO_USE_PCA9685
    if (!driverReady) beginDriver();
    if (!driverOk()) return;
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      if (!hasValidPin(i)) continue;
      int d = (int)currents[i];
      rawWrite(i, d);
      _lastWritten[i] = d;
    }
#elif SERVO_NATIVE_ESP32_LEDC
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      if (!hasValidPin(i)) continue;
      int d = (int)currents[i];
      rawWrite(i, d);
      _lastWritten[i] = d;
    }
#else
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      if (!hasValidPin(i)) continue;
      if (!servos[i].attached()) servos[i].attach(pinMap[i], SERVO_MIN_US, SERVO_MAX_US);
      int d = (int)currents[i];
      servos[i].write(d);
      _lastWritten[i] = d;
    }
#endif
  }

  void detachOne(int index) {
    if (index < 0 || index >= SERVO_COUNT_TOTAL) return;
    _lastWritten[index] = -1;
    if (!hasValidPin(index)) return;
#if SERVO_USE_PCA9685
    if (!driverOk()) return;
    channelFullOff((uint8_t)pinMap[index]);
#elif SERVO_NATIVE_ESP32_LEDC
    detachNativePin(index);
#else
    if (servos[index].attached()) servos[index].detach();
#endif
  }

  void reattachOne(int index) {
    if (index < 0 || index >= SERVO_COUNT_TOTAL || _estopped) return;
    if (!hasValidPin(index)) return;
#if SERVO_USE_PCA9685
    if (!driverOk()) return;
    int d = (int)currents[index];
    rawWrite(index, d);
    _lastWritten[index] = d;
#elif SERVO_NATIVE_ESP32_LEDC
    int d = (int)currents[index];
    rawWrite(index, d);
    _lastWritten[index] = d;
#else
    if (!servos[index].attached()) servos[index].attach(pinMap[index], SERVO_MIN_US, SERVO_MAX_US);
    int d = (int)currents[index];
    servos[index].write(d);
    _lastWritten[index] = d;
#endif
  }

  bool isSettled(float eps = 0.7f) const {
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      if (fabs(targets[i] - currents[i]) > eps) return false;
    }
    return true;
  }

#if SERVO_USE_PCA9685
  bool getPcaDiag(uint8_t &mode1, uint8_t &mode2, uint8_t &prescale, uint16_t &panOffTicks) {
    if (!driverOk() || !hasValidPin(0)) return false;
    mode1 = i2cRead8(MODE1);
    mode2 = i2cRead8(MODE2);
    prescale = i2cRead8(PRESCALE);
    uint8_t reg = LED0_ON_L + 4 * (uint8_t)pinMap[0] + 2; // OFF_L
    uint8_t lo = i2cRead8(reg);
    uint8_t hi = i2cRead8(reg + 1);
    panOffTicks = (uint16_t)lo | ((uint16_t)(hi & 0x1F) << 8);
    return true;
  }
#endif

private:
  static bool isPinValid(int8_t pin) {
#if SERVO_USE_PCA9685
    return (pin >= 0 && pin < 16);
#elif defined(ARDUINO_ARCH_ESP32)
    return (pin >= 1 && pin <= 48 && pin != 19 && pin != 20 && !(pin >= 22 && pin <= 37) && pin != 43 && pin != 44);
#else
    return (pin >= 0 && pin <= 48);
#endif
  }

  bool hasValidPin(int index) const {
    return (index >= 0 && index < SERVO_COUNT_TOTAL && isPinValid(pinMap[index]));
  }

  void attachAllImpl(const int8_t pins[SERVO_COUNT_TOTAL], const uint8_t *initDeg, bool progmem) {
    _estopped = false;
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      pinMap[i] = pins[i];
      targets[i] = progmem ? readPoseByteProgmem(initDeg, i) : initDeg[i];
      currents[i] = targets[i];
      _lastWritten[i] = -1;
    }
    beginDriver();
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      if (!hasValidPin(i)) continue;
      int d = (int)targets[i];
      if (driverOk()) {
        rawWrite(i, d);
        _lastWritten[i] = d;
      }
    }
    lastUpdate = millis();
  }

  static uint8_t readPoseByteProgmem(const uint8_t *pose, int index) {
#if defined(ARDUINO_ARCH_AVR)
    return pgm_read_byte(&pose[index]);
#else
    return pose[index];
#endif
  }

#if SERVO_USE_PCA9685
  static constexpr uint8_t MODE1 = 0x00;
  static constexpr uint8_t MODE2 = 0x01;
  static constexpr uint8_t PRESCALE = 0xFE;
  static constexpr uint8_t LED0_ON_L = 0x06;
  static constexpr uint8_t ALL_LED_OFF_H = 0xFD;

  bool i2cPing() const {
    Wire.beginTransmission(PCA9685_ADDR);
    uint8_t st = Wire.endTransmission();
    Protocol::pollWireTimeout();
    return (st == 0);
  }
  void i2cWrite8(uint8_t reg, uint8_t val) {
    Wire.beginTransmission(PCA9685_ADDR);
    Wire.write(reg);
    Wire.write(val);
    Protocol::recordWireStatus(Wire.endTransmission());
  }
  uint8_t i2cRead8(uint8_t reg) {
    Wire.beginTransmission(PCA9685_ADDR);
    Wire.write(reg);
    Protocol::recordWireStatus(Wire.endTransmission());
    Wire.requestFrom((int)PCA9685_ADDR, 1);
    Protocol::pollWireTimeout();
    return Wire.available() ? Wire.read() : 0;
  }
  void setPwmFreq(float hz) {
    float prescaleval = 25000000.0f / 4096.0f / hz - 1.0f;
    uint8_t prescale = (uint8_t)floor(prescaleval + 0.5f);
    i2cWrite8(MODE1, 0x11); // SLEEP=1, ALLCALL=1 (required before writing PRESCALE)
    i2cWrite8(PRESCALE, prescale);
    i2cWrite8(MODE1, 0x21); // AI=1, ALLCALL=1, SLEEP=0 (wake 25MHz osc)
    delay(5);
    i2cWrite8(MODE1, 0xA1); // RESTART=1, AI=1, ALLCALL=1
  }
  void setPwm(uint8_t ch, uint16_t on, uint16_t off) {
    uint8_t reg = LED0_ON_L + 4 * ch;
    // Write each register explicitly so clones or resets never depend solely on AI burst
    i2cWrite8(reg,     (uint8_t)(on & 0xFF));
    i2cWrite8(reg + 1, (uint8_t)((on >> 8) & 0x0F));
    i2cWrite8(reg + 2, (uint8_t)(off & 0xFF));
    i2cWrite8(reg + 3, (uint8_t)((off >> 8) & 0x0F));
  }
  void channelFullOff(uint8_t ch) {
    uint8_t reg = LED0_ON_L + 4 * ch;
    i2cWrite8(reg,     0x00);
    i2cWrite8(reg + 1, 0x00);
    i2cWrite8(reg + 2, 0x00);
    i2cWrite8(reg + 3, 0x10);
  }
  uint16_t usToTicks(int us) {
    long ticks = (long)us * 4096L / 20000L;
    if (ticks < 0) ticks = 0;
    if (ticks > 4095) ticks = 4095;
    return (uint16_t)ticks;
  }
  void angleWrite(uint8_t ch, int deg) {
    deg = constrain(deg, 0, 180);
    int us = SERVO_MIN_US + (int)((long)(SERVO_MAX_US - SERVO_MIN_US) * deg / 180L);
    uint16_t off = usToTicks(us);
    setPwm(ch, 0, off);
  }
  void beginDriver() {
    if (driverReady && driverPresent) {
      // Recover if chip had a brownout / reset back into SLEEP mode
      uint8_t m1 = i2cRead8(MODE1);
      if ((m1 & 0x10) == 0) return;
      driverReady = false;
    }
    unsigned long now = millis();
    if (_triedInit && (unsigned long)(now - _lastRetryMs) < 1000UL) return;
    _triedInit = true;
    _lastRetryMs = now;

    Protocol::beginWire();
    driverPresent = i2cPing();
    if (!driverPresent) {
      // Leave driverReady false so later power-up / reconnect recovers automatically
      driverReady = false;
      return;
    }
    i2cWrite8(MODE2, 0x04);          // OUTDRV=1 totem-pole push-pull output stage
    i2cWrite8(ALL_LED_OFF_H, 0x00);  // Clear any latched global FULL_OFF
    setPwmFreq(SERVO_FREQ_HZ);
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) _lastWritten[i] = -1;
    driverReady = true;
  }
  void rawWrite(int index, int deg) {
    if (!hasValidPin(index)) return;
    if (!driverOk()) beginDriver();
    if (!driverOk()) return;
    angleWrite((uint8_t)pinMap[index], deg);
  }
  bool driverReady{false};
  bool driverPresent{false};
  bool _triedInit{false};
  unsigned long _lastRetryMs{0};
#elif SERVO_NATIVE_ESP32_LEDC
  bool ledcAttached[SERVO_COUNT_TOTAL] = {false, false, false, false};
  bool nativeReady{true};

  static uint32_t degToLedcDuty(int deg) {
    deg = constrain(deg, 0, 180);
    int us = SERVO_MIN_US + (int)((long)(SERVO_MAX_US - SERVO_MIN_US) * deg / 180L);
    uint64_t num = (uint64_t)us * (1ULL << SERVO_LEDC_RES_BITS) * (uint64_t)SERVO_FREQ_HZ;
    return (uint32_t)(num / 1000000ULL);
  }

  bool attachNativePin(int index) {
    if (!hasValidPin(index)) return false;
    if (ledcAttached[index]) return true;
    uint8_t ch = (uint8_t)(SERVO_LEDC_CH_BASE + index);
    bool ok = ledcAttachChannel((uint8_t)pinMap[index], (uint32_t)SERVO_FREQ_HZ, SERVO_LEDC_RES_BITS, ch);
    ledcAttached[index] = ok;
    SERIAL_IO.print(F("{\"info\":\"servo_pwm_attach\",\"idx\":"));
    SERIAL_IO.print(index);
    SERIAL_IO.print(F(",\"pin\":"));
    SERIAL_IO.print((int)pinMap[index]);
    SERIAL_IO.print(F(",\"ch\":"));
    SERIAL_IO.print((int)ch);
    SERIAL_IO.print(F(",\"ok\":"));
    SERIAL_IO.print(ok ? F("true") : F("false"));
    SERIAL_IO.println('}');
    return ok;
  }

  void detachNativePin(int index) {
    if (!hasValidPin(index) || !ledcAttached[index]) return;
    ledcWrite((uint8_t)pinMap[index], 0);
    ledcDetach((uint8_t)pinMap[index]);
    ledcAttached[index] = false;
  }

  void beginDriver() {
    int validCount = 0;
    int okCount = 0;
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      if (!hasValidPin(i)) continue;
      validCount++;
      if (attachNativePin(i)) {
        okCount++;
        ledcWrite((uint8_t)pinMap[i], degToLedcDuty((int)targets[i]));
      }
    }
    nativeReady = (validCount == 0 || okCount > 0);
  }

  void rawWrite(int index, int deg) {
    if (!hasValidPin(index)) return;
    if (!ledcAttached[index] && !attachNativePin(index)) return;
    ledcWrite((uint8_t)pinMap[index], degToLedcDuty(deg));
  }
#else
  mutable Servo servos[SERVO_COUNT_TOTAL];
  void beginDriver() {
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      if (!hasValidPin(i)) continue;
      servos[i].attach(pinMap[i], SERVO_MIN_US, SERVO_MAX_US);
      servos[i].write((int)targets[i]);
    }
  }
  void rawWrite(int index, int deg) {
    if (!hasValidPin(index)) return;
    if (!servos[index].attached()) servos[index].attach(pinMap[index], SERVO_MIN_US, SERVO_MAX_US);
    servos[index].write(deg);
  }
#endif
  float currents[SERVO_COUNT_TOTAL] = {0};
  float targets[SERVO_COUNT_TOTAL]  = {0};
  int16_t _lastWritten[SERVO_COUNT_TOTAL] = {-1, -1, -1, -1};
  float speed{SPEED_DEG_PER_S};
  float _savedSpeed{SPEED_DEG_PER_S};
  bool _hasSavedSpeed{false};
  bool _estopped{false};
  unsigned long lastUpdate{0};
  int8_t pinMap[SERVO_COUNT_TOTAL] = {-1, -1, -1, -1};
};

#endif // ROBOT_SERVO_BUS_H
