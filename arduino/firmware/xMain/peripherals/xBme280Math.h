// BME280 / BMP280 compensation from the Bosch datasheet (floating point version). Plain C++ so the
// datasheet example can be checked on the PC.
#ifndef SENTRY_PERIPHERALS_BME280_MATH_H
#define SENTRY_PERIPHERALS_BME280_MATH_H

#include <stdint.h>

struct Bme280Cal {
  uint16_t t1 = 0;
  int16_t t2 = 0, t3 = 0;
  uint16_t p1 = 0;
  int16_t p2 = 0, p3 = 0, p4 = 0, p5 = 0, p6 = 0, p7 = 0, p8 = 0, p9 = 0;
  uint8_t h1 = 0, h3 = 0;
  int16_t h2 = 0, h4 = 0, h5 = 0;
  int8_t h6 = 0;

  static uint16_t u16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }

  void loadTp(const uint8_t *r) { // 24 bytes from 0x88
    t1 = u16(r);
    int16_t *t[] = {&t2, &t3};
    for (int i = 0; i < 2; ++i) *t[i] = (int16_t)u16(r + 2 + 2 * i);
    p1 = u16(r + 6);
    int16_t *p[] = {&p2, &p3, &p4, &p5, &p6, &p7, &p8, &p9};
    for (int i = 0; i < 8; ++i) *p[i] = (int16_t)u16(r + 8 + 2 * i);
  }
  void loadH(uint8_t h1Reg, const uint8_t *r) { // 0xA1 and 7 bytes from 0xE1
    h1 = h1Reg;
    h2 = (int16_t)u16(r);
    h3 = r[2];
    h4 = (int16_t)(((int8_t)r[3] * 16) | (r[4] & 0x0F));
    h5 = (int16_t)(((int8_t)r[5] * 16) | (r[4] >> 4));
    h6 = (int8_t)r[6];
  }

  double fine(int32_t adcT) const {
    const double a = (adcT / 16384.0 - t1 / 1024.0) * t2;
    const double b = adcT / 131072.0 - t1 / 8192.0;
    return a + b * b * t3;
  }
  static float celsius(double tFine) { return (float)(tFine / 5120.0); }

  float hPa(int32_t adcP, double tFine) const {
    double v1 = tFine / 2.0 - 64000.0;
    double v2 = v1 * v1 * p6 / 32768.0;
    v2 += v1 * p5 * 2.0;
    v2 = v2 / 4.0 + p4 * 65536.0;
    v1 = (p3 * v1 * v1 / 524288.0 + p2 * v1) / 524288.0;
    v1 = (1.0 + v1 / 32768.0) * p1;
    if (v1 == 0.0) return 0.0f;
    double p = (1048576.0 - adcP - v2 / 4096.0) * 6250.0 / v1;
    p += (p9 * p * p / 2147483648.0 + p * p8 / 32768.0 + p7) / 16.0;
    return (float)(p / 100.0);
  }

  float percent(int32_t adcH, double tFine) const {
    double h = tFine - 76800.0;
    h = (adcH - (h4 * 64.0 + h5 / 16384.0 * h)) *
        (h2 / 65536.0 * (1.0 + h6 / 67108864.0 * h * (1.0 + h3 / 67108864.0 * h)));
    h *= 1.0 - h1 * h / 524288.0;
    return (float)(h < 0.0 ? 0.0 : (h > 100.0 ? 100.0 : h));
  }
};

#endif // SENTRY_PERIPHERALS_BME280_MATH_H
