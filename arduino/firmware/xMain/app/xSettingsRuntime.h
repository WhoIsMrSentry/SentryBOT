// Connects the settings table to the robot: apply, save to NVS, settings_get / settings_set, web schema.
#ifndef SENTRY_APP_SETTINGS_RUNTIME_H
#define SENTRY_APP_SETTINGS_RUNTIME_H

#include <Arduino.h>
#include <Preferences.h>
#include "xSettings.h"
#include "xPowerManager.h"
#include "../xNvsStorage.h"
#include "../xPeripherals.h"
#include "../xProtocol.h"
#include "../xRobot.h"

extern Robot robot;
extern OnboardStatusLed g_statusLed;
extern bool g_avoidEnable;
void applyLiveliness(int mode); // xCommands.h: 0 off, 1 breathe, 2 micro
void applySoundOutput(int out, uint16_t passiveHz); // xMain.ino

static const char SETTINGS_NVS[] = "sentryset";
static uint32_t g_settingsDirty = 0; // one bit per setting waiting for the flash write
static unsigned long g_settingsDirtyMs = 0;
static_assert(SETTING_COUNT <= 32, "g_settingsDirty is a 32-bit mask");

static inline bool isPidSetting(SettingId id) { return id == SET_KP || id == SET_KI || id == SET_KD; }

static inline void applySetting(SettingId id) {
  const float v = g_settings.get(id);
  switch (id) {
    case SET_BACKLIGHT:
#if LCD_ENABLED
      if (g_lcd1Ok) g_lcd1.setBacklight(v != 0.0f);
#endif
      break;
    case SET_ACCEL: robot.steppers.setVelocityAccel(v); break;
    case SET_AVOID: g_avoidEnable = (v != 0.0f); break;
    case SET_SERVO: robot.setServoSpeed(v); break;
    case SET_LIVE: applyLiveliness((int)v); break;
    case SET_CHEM:
    case SET_CELLS:
    case SET_MAH: g_power.batteryProfileChanged(); break;
    case SET_FAN_MODE:
    case SET_FAN:
      if (g_settings.on(SET_FAN_MODE)) g_power.setFanDuty((uint8_t)g_settings.getInt(SET_FAN));
      else g_power.setFanAuto();
      break;
    case SET_SOUND_OUT:
    case SET_FREQ: applySoundOutput(g_settings.getInt(SET_SOUND_OUT), (uint16_t)g_settings.getInt(SET_FREQ)); break;
    case SET_LED: g_statusLed.setBrightness((uint8_t)v); break;
    case SET_KP:
    case SET_KI:
    case SET_KD:
      for (uint8_t m = 0; m < 2; ++m) {
        robot.steppers.configurePid(m, g_settings.get(SET_KP), g_settings.get(SET_KI), g_settings.get(SET_KD));
      }
      break;
    default: break; // read where they are used (toast time, drive speed, head limits, ...)
  }
}

// A command changed the running value: menu and web show it, the saved value stays.
static inline void settingLive(SettingId id, float v) {
  if (g_settings.put(id, v)) applySetting(id);
}

// The user changed it on the LCD or in the browser: apply now, save shortly after.
static inline bool settingSave(SettingId id, float v) {
  if (!Settings::inRange(id, v)) return false;
  if (g_settings.put(id, v)) applySetting(id);
  g_settingsDirty |= 1UL << id;
  g_settingsDirtyMs = millis();
  return true;
}

static inline void settingsWriteOne(Preferences &p, SettingId id) {
  if (id == SET_FREQ) SentryStorage::saveBuzzerFreqs((uint16_t)g_settings.getInt(id), (uint16_t)g_settings.getInt(id));
  else if (!isPidSetting(id)) p.putFloat(SETTING_DEFS[id].key, g_settings.get(id));
}

static inline void settingsFlush() {
  if (!g_settingsDirty) return;
  const uint32_t pidMask = (1UL << SET_KP) | (1UL << SET_KI) | (1UL << SET_KD);
  Preferences p;
  if (!p.begin(SETTINGS_NVS, false)) return;
  for (uint8_t i = 0; i < SETTING_COUNT; ++i) {
    if (g_settingsDirty & (1UL << i)) settingsWriteOne(p, (SettingId)i);
  }
  p.end();
  if (g_settingsDirty & pidMask) {
    robot.steppers.savePidToEeprom(0);
    robot.steppers.savePidToEeprom(1);
  }
  g_settingsDirty = 0;
}

static inline void settingsTick(unsigned long now) {
  if (g_settingsDirty && !robot.isDriving() && (unsigned long)(now - g_settingsDirtyMs) >= SETTINGS_SAVE_DELAY_MS) settingsFlush();
}

// Values only (very early in setup: the power manager needs the battery profile).
static inline void settingsLoad() {
  Preferences p;
  if (p.begin(SETTINGS_NVS, true)) {
    for (uint8_t i = 0; i < SETTING_COUNT; ++i) {
      if (p.isKey(SETTING_DEFS[i].key)) g_settings.put((SettingId)i, p.getFloat(SETTING_DEFS[i].key, SETTING_DEFS[i].def));
    }
    p.end();
  }
  uint16_t loud = (uint16_t)g_settings.getInt(SET_FREQ), quiet = loud;
  if (SentryStorage::loadBuzzerFreqs(loud, quiet)) g_settings.put(SET_FREQ, loud);
}

// The gains live in the stepper driver (saved per motor); motor 0 is shown.
static inline void settingsSyncPid() {
  float kp, ki, kd;
  robot.steppers.getPidGains(0, kp, ki, kd);
  g_settings.put(SET_KP, kp);
  g_settings.put(SET_KI, ki);
  g_settings.put(SET_KD, kd);
}

static inline void settingsApplyAll() {
  settingsSyncPid();
  for (uint8_t i = 0; i < SETTING_COUNT; ++i) {
    if (!isPidSetting((SettingId)i)) applySetting((SettingId)i);
  }
}

static inline void settingsReset() {
  for (uint8_t i = 0; i < SETTING_COUNT; ++i) settingSave((SettingId)i, SETTING_DEFS[i].def);
}

static inline void writeSettingValue(Print &out, SettingId id, float v) {
  out.print(v, SETTING_DEFS[id].step < 1.0f ? 2 : 0);
}

// {"home":0,"speed":600,...}
static inline void writeSettingValues(Print &out) {
  out.print('{');
  for (uint8_t i = 0; i < SETTING_COUNT; ++i) {
    if (i) out.print(',');
    out.print('"');
    out.print(SETTING_DEFS[i].key);
    out.print(F("\":"));
    writeSettingValue(out, (SettingId)i, g_settings.get((SettingId)i));
  }
  out.print('}');
}

// "set":{"speed":700,"avoid":1}. Everything is checked first, so a bad value changes nothing.
static inline void handleSettingsSet(const String &line) {
  int from = -1, to = -1;
  if (!Protocol::findObjectBounds(line, F("\"set\":"), from, to)) { Protocol::sendErr(F("no_set")); return; }
  float values[SETTING_COUNT];
  bool has[SETTING_COUNT] = {};
  uint8_t n = 0;
  for (uint8_t i = 0; i < SETTING_COUNT; ++i) {
    char key[20];
    snprintf(key, sizeof(key), "\"%s\":", SETTING_DEFS[i].key);
    values[i] = Protocol::parseJsonFloatAfter(line, reinterpret_cast<const __FlashStringHelper *>(key), 0.0f, &has[i], from, to);
    if (!has[i]) continue;
    if (!Settings::inRange((SettingId)i, values[i])) { Protocol::sendErr(String(F("bad_value_")) + SETTING_DEFS[i].key); return; }
    ++n;
  }
  if (n == 0) { Protocol::sendErr(F("unknown_setting")); return; }
  for (uint8_t i = 0; i < SETTING_COUNT; ++i) {
    if (has[i]) settingSave((SettingId)i, values[i]);
  }
  Protocol::sendOk(F("settings_set"));
}

static inline void handleSettingsGet() {
  Print &out = Protocol::replyStream();
  out.print(F("{\"ok\":true,\"settings\":"));
  writeSettingValues(out);
  Protocol::endJsonReply(out);
}

#endif // SENTRY_APP_SETTINGS_RUNTIME_H
