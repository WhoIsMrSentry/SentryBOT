// One table for everything the user may change. The LCD forms, the web forms, the
// settings_get / settings_set commands and the NVS keys are all generated from it.
// Plain C++ on purpose: the table and the LCD menu are also compiled and tested on the PC.
#ifndef SENTRY_APP_SETTINGS_H
#define SENTRY_APP_SETTINGS_H

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../xConfig.h"

// X(ID, key, LCD label, web label, web group, default, min, max, step, unit, LCD options, web options)
// LCD texts are ASCII (the panel has no Turkish letters); ` stands for the degree sign.
#define SETTINGS_TABLE(X) \
  X(HOME,       "home",      "Ana ekran",    "Ana ekran düzeni",            "ekran",    MENU_HOME_STYLE,              0,    2,     1,    "",     "Ozet|Yuz|Saat",               "Özet|Yüz|Saat") \
  X(BACKLIGHT,  "backlight", "LCD isigi",    "LCD arka ışığı",              "ekran",    1,                            0,    1,     1,    "",     "Kapali|Acik",                 "Kapalı|Açık") \
  X(TOAST_S,    "toast",     "Bildirim",     "Bildirim süresi",             "ekran",    MENU_TOAST_S,                 2,    10,    1,    "s",    nullptr,                       nullptr) \
  X(SPEED,      "speed",     "Surus hizi",   "Sürüş hızı",                  "hareket",  MENU_DRIVE_SPEED,             100,  2000,  100,  "",     nullptr,                       nullptr) \
  X(ACCEL,      "accel",     "Ivme",         "İvme",                        "hareket",  STEPPER_VEL_ACCEL,            200,  4000,  200,  "",     nullptr,                       nullptr) \
  X(AVOID,      "avoid",     "Kacinma",      "Engelden kaçınma",            "hareket",  AVOID_ENABLE_DEFAULT,         0,    1,     1,    "",     "Kapali|Acik",                 "Kapalı|Açık") \
  X(AVOID_CM,   "avoidCm",   "Engel siniri", "Engel sınırı",                "hareket",  AVOID_DISTANCE_CM,            10,   80,    5,    "cm",   nullptr,                       nullptr) \
  X(SERVO,      "servo",     "Servo hizi",   "Servo hızı",                  "kafa",     SPEED_DEG_PER_S,              10,   240,   10,   "`/s",  nullptr,                       nullptr) \
  X(LIVE,       "live",      "Canlilik",     "Canlılık",                    "kafa",     LIVELINESS_DEFAULT,           0,    2,     1,    "",     "Kapali|Nefes|Mikro",          "Kapalı|Nefes|Mikro") \
  X(PAN_LO,     "panMin",    "Pan alt",      "Pan alt sınırı",              "kafa",     PAN_MIN,                      0,    90,    5,    "`",    nullptr,                       nullptr) \
  X(PAN_HI,     "panMax",    "Pan ust",      "Pan üst sınırı",              "kafa",     PAN_MAX,                      90,   180,   5,    "`",    nullptr,                       nullptr) \
  X(TILT_LO,    "tiltMin",   "Tilt alt",     "Tilt alt sınırı",             "kafa",     TILT_MIN,                     0,    90,    5,    "`",    nullptr,                       nullptr) \
  X(TILT_HI,    "tiltMax",   "Tilt ust",     "Tilt üst sınırı",             "kafa",     TILT_MAX,                     90,   180,   5,    "`",    nullptr,                       nullptr) \
  X(CHEM,       "chem",      "Pil tipi",     "Pil tipi",                    "guc",      (PDB_BATT_CHEMISTRY - PDB_CHEM_LIION), 0, 2, 1,  "",     "Li-ion|LiFePO4|Kursun",       "Li-ion|LiFePO4|Kurşun asit") \
  X(CELLS,      "cells",     "Hucre sayisi", "Hücre sayısı (0 = pil yok)",  "guc",      PDB_BATT_CELLS,               0,    8,     1,    "S",    nullptr,                       nullptr) \
  X(MAH,        "mah",       "Kapasite",     "Kapasite (0 = bilinmiyor)",   "guc",      PDB_BATT_CAPACITY_MAH,        0,    20000, 100,  "mAh",  nullptr,                       nullptr) \
  X(FAN_MODE,   "fanMode",   "Fan",          "Fan",                         "guc",      0,                            0,    1,     1,    "",     "Oto|Elle",                    "Otomatik|Elle") \
  X(FAN,        "fan",       "Fan gucu",     "Fan gücü (elle)",             "guc",      FAN_MANUAL_DUTY_PCT,          0,    100,   10,   "%",    nullptr,                       nullptr) \
  X(SOUND_OUT,  "out",       "Cikis",        "Ses çıkışı",                  "ses",      0,                            0,    3,     1,    "",     "Pasif|Aktif|Ikisi|Sessiz",    "Pasif buzzer|Aktif buzzer|İkisi|Sessiz") \
  X(FREQ,       "freq",      "Frekans",      "Pasif buzzer frekansı",       "ses",      BUZZER_FREQ_DEFAULT_HZ,       200,  4000,  100,  "Hz",   nullptr,                       nullptr) \
  X(BEEP,       "beep",      "Tus sesi",     "Tuş sesi",                    "ses",      MENU_KEY_BEEP,                0,    1,     1,    "",     "Kapali|Acik",                 "Kapalı|Açık") \
  X(LASER_OFF,  "laserOff",  "Lazer suresi", "Lazer kendiliğinden kapanma (0 = hiç)", "ses", LASER_AUTO_OFF_S,        0,    120,   10,   "s",    nullptr,                       nullptr) \
  X(LED,        "led",       "LED isigi",    "Durum LED parlaklığı",        "ses",      STATUS_NEOPIXEL_BRIGHTNESS,   0,    255,   16,   "",     nullptr,                       nullptr) \
  X(NTP,        "ntp",       "Saat agdan",   "Saati internetten al",        "ag",       NTP_ENABLED,                  0,    1,     1,    "",     "Kapali|Acik",                 "Kapalı|Açık") \
  X(FAV,        "fav",       "9 tusu",       "9 tuşu kısayolu",             "kumanda",  0,                            0,    3,     1,    "",     "Surus|Mesafe|Akimlar|Alarmlar", "Sürüş|Mesafe|Akımlar|Alarmlar") \
  X(KP,         "kp",        "Kp",           "Kp",                          "pid",      STEPPER_PID_KP,               0,    5,     0.05, "",     nullptr,                       nullptr) \
  X(KI,         "ki",        "Ki",           "Ki",                          "pid",      STEPPER_PID_KI,               0,    2,     0.01, "",     nullptr,                       nullptr) \
  X(KD,         "kd",        "Kd",           "Kd",                          "pid",      STEPPER_PID_KD,               0,    2,     0.01, "",     nullptr,                       nullptr)

enum SettingId : uint8_t {
#define X(id, ...) SET_##id,
  SETTINGS_TABLE(X)
#undef X
  SETTING_COUNT
};

struct SettingDef {
  const char *key;
  const char *lcd;
  const char *web;
  const char *group;
  float def, lo, hi, step;
  const char *unit;
  const char *opts;    // "A|B|C": the value is the option index
  const char *webOpts;
};

static const SettingDef SETTING_DEFS[SETTING_COUNT] = {
#define X(id, key, lcd, web, group, def, lo, hi, step, unit, opts, webOpts) \
  {key, lcd, web, group, (float)(def), (float)(lo), (float)(hi), (float)(step), unit, opts, webOpts},
    SETTINGS_TABLE(X)
#undef X
};

class Settings {
public:
  Settings() {
    for (uint8_t i = 0; i < SETTING_COUNT; ++i) _v[i] = SETTING_DEFS[i].def;
  }

  static const SettingDef &def(SettingId id) { return SETTING_DEFS[id]; }
  static int find(const char *key) {
    for (uint8_t i = 0; i < SETTING_COUNT; ++i) {
      if (strcmp(SETTING_DEFS[i].key, key) == 0) return i;
    }
    return -1;
  }

  float get(SettingId id) const { return _v[id]; }
  int getInt(SettingId id) const { return (int)lroundf(_v[id]); }
  bool on(SettingId id) const { return getInt(id) != 0; }
  uint32_t rev() const { return _rev; } // changes with every value: the web page reloads its forms

  // Range check only; true when the stored value changed.
  bool put(SettingId id, float v) {
    if (!inRange(id, v)) return false;
    if (SETTING_DEFS[id].step >= 1.0f) v = roundf(v);
    if (v == _v[id]) return false;
    _v[id] = v;
    ++_rev;
    return true;
  }
  static bool inRange(SettingId id, float v) {
    return isfinite(v) && v >= SETTING_DEFS[id].lo && v <= SETTING_DEFS[id].hi;
  }

  // One key press: options wrap around, numbers stop at the ends and stay on the step grid.
  static float bumped(SettingId id, float v, int dir) {
    const SettingDef &d = SETTING_DEFS[id];
    if (d.opts) {
      int n = (int)d.hi + 1;
      return (float)(((int)lroundf(v) + dir + n) % n);
    }
    float k = roundf((v - d.lo) / d.step) + dir;
    float out = d.lo + k * d.step;
    return out < d.lo ? d.lo : (out > d.hi ? d.hi : out);
  }

  // "600", "0.05", "25cm", "Nefes"
  static void format(SettingId id, float v, char *out, size_t n) {
    const SettingDef &d = SETTING_DEFS[id];
    if (d.opts) option(d.opts, (int)lroundf(v), out, n);
    else if (d.step < 1.0f) snprintf(out, n, "%.2f%s", (double)v, d.unit);
    else snprintf(out, n, "%ld%s", lroundf(v), d.unit);
  }

  static void option(const char *opts, int index, char *out, size_t n) {
    const char *p = opts;
    while (index-- > 0 && p) {
      p = strchr(p, '|');
      if (p) ++p;
    }
    if (!p) p = "";
    const char *e = strchr(p, '|');
    size_t len = e ? (size_t)(e - p) : strlen(p);
    if (len >= n) len = n - 1;
    memcpy(out, p, len);
    out[len] = 0;
  }

private:
  float _v[SETTING_COUNT];
  uint32_t _rev{0};
};

extern Settings g_settings;

#endif // SENTRY_APP_SETTINGS_H
