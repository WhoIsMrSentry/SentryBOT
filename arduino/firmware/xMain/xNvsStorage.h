#ifndef SENTRY_NVS_STORAGE_H
#define SENTRY_NVS_STORAGE_H

#include <Arduino.h>
#include <math.h>
#include "xConfig.h"

#if defined(ARDUINO_ARCH_ESP32)
#include <Preferences.h>
#else
#include <EEPROM.h>
#endif

// Persistent calibration storage wrapper:
// - Uses wear-leveled ESP32 NVS (Preferences) in "sentrybot" namespace
// - Falls back to EEPROM on non-ESP32 targets
class SentryStorage {
public:
  static void saveImuOffsets(float pitch, float roll) {
    if (!isfinite(pitch) || !isfinite(roll)) return;
#if defined(ARDUINO_ARCH_ESP32)
    Preferences p;
    if (p.begin("sentrybot", false)) {
      p.putBool("imu_ok", true);
      p.putFloat("imu_p", pitch);
      p.putFloat("imu_r", roll);
      p.end();
    }
#else
    EEPROM.update(EEPROM_ADDR_MAGIC, EEPROM_MAGIC);
    EEPROM.put(EEPROM_ADDR_IMU_OFF, pitch);
    EEPROM.put(EEPROM_ADDR_IMU_OFF + sizeof(float), roll);
#endif
  }

  static bool loadImuOffsets(float &pitch, float &roll) {
#if defined(ARDUINO_ARCH_ESP32)
    Preferences p;
    if (!p.begin("sentrybot", true)) return false;
    bool ok = p.getBool("imu_ok", false);
    float tp = ok ? p.getFloat("imu_p", 0.0f) : 0.0f;
    float tr = ok ? p.getFloat("imu_r", 0.0f) : 0.0f;
    p.end();
    if (!ok || !isfinite(tp) || !isfinite(tr)) return false;
    pitch = tp;
    roll = tr;
    return true;
#else
    if (EEPROM.read(EEPROM_ADDR_MAGIC) != EEPROM_MAGIC) return false;
    float tp = 0.0f, tr = 0.0f;
    EEPROM.get(EEPROM_ADDR_IMU_OFF, tp);
    EEPROM.get(EEPROM_ADDR_IMU_OFF + sizeof(float), tr);
    if (!isfinite(tp) || !isfinite(tr)) return false;
    pitch = tp;
    roll = tr;
    return true;
#endif
  }

  static void saveBuzzerFreqs(uint16_t loudHz, uint16_t quietHz) {
    uint16_t l = (uint16_t)constrain((int)loudHz, 200, 4000);
    uint16_t q = (uint16_t)constrain((int)quietHz, 200, 4000);
#if defined(ARDUINO_ARCH_ESP32)
    Preferences p;
    if (p.begin("sentrybot", false)) {
      p.putBool("buz_ok", true);
      p.putUShort("buz_l", l);
      p.putUShort("buz_q", q);
      p.end();
    }
#else
    EEPROM.put(EEPROM_ADDR_BUZZER_FREQ_LOUD, l);
    EEPROM.put(EEPROM_ADDR_BUZZER_FREQ_QUIET, q);
    EEPROM.update(EEPROM_ADDR_BUZZER_FREQ_MAGIC, EEPROM_BUZZER_MAGIC);
#endif
  }

  static bool loadBuzzerFreqs(uint16_t &loudHz, uint16_t &quietHz) {
#if defined(ARDUINO_ARCH_ESP32)
    Preferences p;
    if (!p.begin("sentrybot", true)) return false;
    bool ok = p.getBool("buz_ok", false);
    uint16_t l = ok ? p.getUShort("buz_l", 1500) : 1500;
    uint16_t q = ok ? p.getUShort("buz_q", 1200) : 1200;
    p.end();
    if (!ok) return false;
    if (l >= 200 && l <= 4000) loudHz = l;
    if (q >= 200 && q <= 4000) quietHz = q;
    return true;
#else
    if (EEPROM.read(EEPROM_ADDR_BUZZER_FREQ_MAGIC) != EEPROM_BUZZER_MAGIC) return false;
    uint16_t l = 0, q = 0;
    EEPROM.get(EEPROM_ADDR_BUZZER_FREQ_LOUD, l);
    EEPROM.get(EEPROM_ADDR_BUZZER_FREQ_QUIET, q);
    if (l >= 200 && l <= 4000) loudHz = l;
    if (q >= 200 && q <= 4000) quietHz = q;
    return true;
#endif
  }

  static void saveHallPpr(uint16_t ppr0, uint16_t ppr1) {
#if defined(ARDUINO_ARCH_ESP32)
    Preferences p;
    if (p.begin("sentrybot", false)) {
      p.putBool("hall_ok", true);
      p.putUShort("ppr0", ppr0);
      p.putUShort("ppr1", ppr1);
      p.end();
    }
#else
    EEPROM.update(EEPROM_ADDR_HALL_MAGIC, EEPROM_HALL_MAGIC);
    EEPROM.put(EEPROM_ADDR_HALL_PPR_0, ppr0);
    EEPROM.put(EEPROM_ADDR_HALL_PPR_1, ppr1);
#endif
  }

  static bool loadHallPpr(uint16_t &ppr0, uint16_t &ppr1) {
#if defined(ARDUINO_ARCH_ESP32)
    Preferences p;
    if (!p.begin("sentrybot", true)) return false;
    bool ok = p.getBool("hall_ok", false);
    uint16_t v0 = ok ? p.getUShort("ppr0", 0) : 0;
    uint16_t v1 = ok ? p.getUShort("ppr1", 0) : 0;
    p.end();
    if (!ok) return false;
    if (v0 > 0 && v0 < 1000) ppr0 = v0;
    if (v1 > 0 && v1 < 1000) ppr1 = v1;
    return true;
#else
    if (EEPROM.read(EEPROM_ADDR_HALL_MAGIC) != EEPROM_HALL_MAGIC) return false;
    uint16_t v0 = 0, v1 = 0;
    EEPROM.get(EEPROM_ADDR_HALL_PPR_0, v0);
    EEPROM.get(EEPROM_ADDR_HALL_PPR_1, v1);
    if (v0 > 0 && v0 < 1000) ppr0 = v0;
    if (v1 > 0 && v1 < 1000) ppr1 = v1;
    return true;
#endif
  }

  static void saveStepperPid(uint8_t id, float kp, float ki, float kd) {
    if (id > 1) return;
#if defined(ARDUINO_ARCH_ESP32)
    Preferences p;
    if (p.begin("sentrybot", false)) {
      if (id == 0) {
        p.putBool("pid0_ok", true);
        p.putFloat("kp0", kp);
        p.putFloat("ki0", ki);
        p.putFloat("kd0", kd);
      } else {
        p.putBool("pid1_ok", true);
        p.putFloat("kp1", kp);
        p.putFloat("ki1", ki);
        p.putFloat("kd1", kd);
      }
      p.end();
    }
#else
    EEPROM.update(EEPROM_ADDR_PID_MAGIC, EEPROM_PID_MAGIC);
    int base = (id == 0) ? EEPROM_ADDR_PID_KP_0 : EEPROM_ADDR_PID_KP_1;
    EEPROM.put(base, kp);
    EEPROM.put(base + 4, ki);
    EEPROM.put(base + 8, kd);
#endif
  }

  static bool loadStepperPid(uint8_t id, float &kp, float &ki, float &kd) {
    if (id > 1) return false;
#if defined(ARDUINO_ARCH_ESP32)
    Preferences p;
    if (!p.begin("sentrybot", true)) return false;
    const char *okKey = (id == 0) ? "pid0_ok" : "pid1_ok";
    bool ok = p.getBool(okKey, false);
    float tkp = ok ? p.getFloat((id == 0) ? "kp0" : "kp1", kp) : 0.0f;
    float tki = ok ? p.getFloat((id == 0) ? "ki0" : "ki1", ki) : 0.0f;
    float tkd = ok ? p.getFloat((id == 0) ? "kd0" : "kd1", kd) : 0.0f;
    p.end();
    if (!ok || !isfinite(tkp) || !isfinite(tki) || !isfinite(tkd)) return false;
    kp = tkp;
    ki = tki;
    kd = tkd;
    return true;
#else
    if (EEPROM.read(EEPROM_ADDR_PID_MAGIC) != EEPROM_PID_MAGIC) return false;
    int base = (id == 0) ? EEPROM_ADDR_PID_KP_0 : EEPROM_ADDR_PID_KP_1;
    float tkp, tki, tkd;
    EEPROM.get(base, tkp);
    EEPROM.get(base + 4, tki);
    EEPROM.get(base + 8, tkd);
    if (!isfinite(tkp) || !isfinite(tki) || !isfinite(tkd)) return false;
    kp = tkp;
    ki = tki;
    kd = tkd;
    return true;
#endif
  }

  // Power-board calibration floats (ACS712 zeros/offsets, sensor-side mV) by key (ESP32 NVS only).
  static void savePowerFloat(const char *key, float v) {
#if defined(ARDUINO_ARCH_ESP32)
    if (!key || !isfinite(v)) return;
    Preferences p;
    if (p.begin("sentrybot", false)) {
      p.putFloat(key, v);
      p.end();
    }
#else
    (void)key; (void)v;
#endif
  }

  static bool loadPowerFloat(const char *key, float &out) {
#if defined(ARDUINO_ARCH_ESP32)
    Preferences p;
    if (!key || !p.begin("sentrybot", true)) return false;
    float v = p.getFloat(key, NAN);
    p.end();
    if (!isfinite(v)) return false;
    out = v;
    return true;
#else
    (void)key; (void)out;
    return false;
#endif
  }
};

#endif // SENTRY_NVS_STORAGE_H
