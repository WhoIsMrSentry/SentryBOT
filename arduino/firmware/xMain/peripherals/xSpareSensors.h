// Drivers for the spare 3.3 V I2C sockets: BME280/BMP280 air, VL53L0X distance, QMC5883L compass.
// Whatever is fitted is found by itself; one short bus access per step, so nothing waits.
#ifndef SENTRY_PERIPHERALS_SPARE_SENSORS_H
#define SENTRY_PERIPHERALS_SPARE_SENSORS_H

#include <Arduino.h>
#include <Wire.h>
#include "xBme280Math.h"
#include "xI2cScan.h"

struct SpareReadings { float airC = NAN, airRh = NAN, airHpa = NAN, tofCm = NAN, heading = NAN; };

class SpareSensors {
public:
  const SpareReadings &get() const { return _r; }

  void tick(unsigned long now, bool driving) {
    if ((now - _stepMs) < SPARE_SENSOR_STEP_MS) return;
    _stepMs = now;
    if (!driving && (_probeMs == 0 || (now - _probeMs) >= SPARE_SENSOR_PROBE_MS)) { _probeMs = now; probe(); return; }
    switch (_turn = (uint8_t)((_turn + 1) % 3)) {
      case 0: if (_bme) readAir(); break;
      case 1: if (_tof) readTof(); break;
      default: if (_mag) readCompass(); break;
    }
  }

private:
  static constexpr uint8_t TOF = 0x29, MAG = 0x0D;
  static constexpr uint16_t TOF_OUT_OF_RANGE_MM = 8000; // the chip answers 8190 when nothing is in reach

  static bool put(uint8_t addr, uint8_t reg, uint8_t v) {
    Wire.beginTransmission(addr);
    Wire.write(reg);
    Wire.write(v);
    return Wire.endTransmission() == 0;
  }
  static bool read(uint8_t addr, uint8_t reg, uint8_t *out, uint8_t n) {
    Wire.beginTransmission(addr);
    Wire.write(reg);
    if (Wire.endTransmission() != 0 || Wire.requestFrom((int)addr, (int)n) != n) return false;
    for (uint8_t i = 0; i < n; ++i) out[i] = (uint8_t)Wire.read();
    return true;
  }

  // Sockets that are still empty are asked again now and then.
  void probe() {
    if (!_bme) for (uint8_t a : {(uint8_t)0x76, (uint8_t)0x77}) if (!_bme && beginAir(a)) _bme = a;
    if (!_tof && present(TOF, "vl53l0x")) { _tof = true; put(TOF, 0x00, 0x01); }
    if (!_mag && present(MAG, "qmc5883l")) _mag = put(MAG, 0x0B, 0x01) && put(MAG, 0x09, 0x11); // 10 Hz, 8 G, continuous
  }
  static bool present(uint8_t addr, const char *name) {
    const char *found = Protocol::i2cProbe(addr) ? I2cScan::identify(addr) : nullptr;
    return found && strcmp(found, name) == 0;
  }

  bool beginAir(uint8_t addr) {
    _hum = present(addr, "bme280");
    if (!_hum && !present(addr, "bmp280")) return false;
    uint8_t tp[24], h[7], h1 = 0;
    if (!read(addr, 0x88, tp, sizeof(tp))) return false;
    _cal.loadTp(tp);
    if (_hum) {
      if (!read(addr, 0xA1, &h1, 1) || !read(addr, 0xE1, h, sizeof(h))) return false;
      _cal.loadH(h1, h);
      put(addr, 0xF2, 0x01); // humidity x1
    }
    return put(addr, 0xF5, 0xA8) && put(addr, 0xF4, 0x27); // 1 s standby, filter 4; T x1, P x1, normal mode
  }

  void readAir() {
    uint8_t b[8];
    if (!read(_bme, 0xF7, b, _hum ? 8 : 6)) { _bme = 0; _r.airC = _r.airRh = _r.airHpa = NAN; return; }
    const int32_t p = ((int32_t)b[0] << 12) | (b[1] << 4) | (b[2] >> 4);
    const int32_t t = ((int32_t)b[3] << 12) | (b[4] << 4) | (b[5] >> 4);
    if (t == 0x80000) return; // no measurement yet
    const double fine = _cal.fine(t);
    _r.airC = Bme280Cal::celsius(fine);
    _r.airHpa = _cal.hPa(p, fine);
    if (_hum) _r.airRh = _cal.percent(((int32_t)b[6] << 8) | b[7], fine);
  }

  // Single measurements with the chip's own factory tuning: read the last one, start the next.
  void readTof() {
    uint8_t st, mm[2];
    if (!read(TOF, 0x13, &st, 1)) { _tof = false; _r.tofCm = NAN; return; }
    if (!(st & 0x07)) return; // still measuring
    if (read(TOF, 0x1E, mm, 2)) {
      const uint16_t v = (uint16_t)((mm[0] << 8) | mm[1]);
      _r.tofCm = v >= TOF_OUT_OF_RANGE_MM ? NAN : v / 10.0f;
    }
    put(TOF, 0x0B, 0x01);
    put(TOF, 0x00, 0x01);
  }

  // Level heading. The robot's own magnetism is removed with the smallest and largest value seen.
  void readCompass() {
    uint8_t b[6], st;
    if (!read(MAG, 0x06, &st, 1)) { _mag = false; _r.heading = NAN; return; }
    if (!(st & 0x01) || !read(MAG, 0x00, b, sizeof(b))) return;
    const float v[2] = {(float)(int16_t)Bme280Cal::u16(b), (float)(int16_t)Bme280Cal::u16(b + 2)};
    float c[2];
    for (uint8_t i = 0; i < 2; ++i) {
      _lo[i] = min(_lo[i], v[i]);
      _hi[i] = max(_hi[i], v[i]);
      c[i] = v[i] - (_lo[i] + _hi[i]) / 2.0f;
    }
    if (_hi[0] - _lo[0] < COMPASS_MIN_SPAN || _hi[1] - _lo[1] < COMPASS_MIN_SPAN) { c[0] = v[0]; c[1] = v[1]; } // not turned yet
    const float deg = atan2f(c[1], c[0]) * RAD_TO_DEG;
    _r.heading = deg < 0.0f ? deg + 360.0f : deg;
  }

  static constexpr float COMPASS_MIN_SPAN = 1000.0f; // raw units at 8 G: about a third of the earth's field span

  SpareReadings _r;
  Bme280Cal _cal;
  uint8_t _bme{0}; // address, 0 = none
  bool _hum{false}, _tof{false}, _mag{false};
  float _lo[2]{1e9f, 1e9f}, _hi[2]{-1e9f, -1e9f};
  uint8_t _turn{0};
  unsigned long _stepMs{0}, _probeMs{0};
};

extern SpareSensors g_spare; // xMain.ino

#endif // SENTRY_PERIPHERALS_SPARE_SENSORS_H
