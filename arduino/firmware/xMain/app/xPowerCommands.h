// NDJSON / HTTP commands for the power board. Payloads are built on the Pi by
// modules/arduino_serial/contract.py (build_power_*_cmd, build_fan_cmd).
#ifndef SENTRY_APP_POWER_COMMANDS_H
#define SENTRY_APP_POWER_COMMANDS_H

#include <Arduino.h>
#include "../xConfig.h"
#include "../xProtocol.h"
#include "../xRobot.h"
#include "xPowerManager.h"
#include "xSettingsRuntime.h"

extern Robot robot;

static inline void replyPowerResult(const char *err, const __FlashStringHelper *okMsg) {
  if (err) Protocol::sendErr(String(err));
  else Protocol::sendOk(okMsg);
}

static inline bool parsePowerRail(const String &name, PowerRail &rail) {
  if (name == F("motor") || name.length() == 0) rail = PWR_RAIL_MOTOR;
  else if (name == F("pi")) rail = PWR_RAIL_PI;
  else if (name == F("5v")) rail = PWR_RAIL_5V;
  else return false;
  return true;
}

static inline void handlePowerRail(const String &line) {
  String rail = Protocol::parseJsonStringAfter(line, F("\"rail\":"));
  bool hasOn = false;
  bool on = Protocol::parseJsonBoolAfter(line, F("\"on\":"), false, &hasOn);
  if (!hasOn) { Protocol::sendErr(F("missing_on")); return; }
  if (rail == F("motor")) { replyPowerResult(g_power.setMotorRail(on), on ? F("motor_rail_on") : F("motor_rail_off")); return; }
  // Cutting the Pi abruptly is never offered: use power_pi_off (delayed, after a clean halt).
  if (rail == F("pi")) { replyPowerResult(on ? g_power.powerOnPi() : "use_power_pi_off", F("pi_rail_on")); return; }
  Protocol::sendErr(F("bad_rail"));
}

static inline void handlePowerPiOff(const String &line) {
  long ms = Protocol::parseJsonLongAfter(line, F("\"delay_ms\":"), 20000L);
  if (ms < (long)PDB_PI_OFF_MIN_DELAY_MS || ms > (long)PDB_PI_OFF_MAX_DELAY_MS) { Protocol::sendErr(F("bad_delay_ms")); return; }
  replyPowerResult(g_power.schedulePiOff((uint32_t)ms), F("pi_off_scheduled"));
}

static inline void handlePowerCal(const String &line) {
  PowerRail rail = PWR_RAIL_MOTOR;
  if (!parsePowerRail(Protocol::parseJsonStringAfter(line, F("\"rail\":")), rail)) { Protocol::sendErr(F("bad_rail")); return; }
  replyPowerResult(g_power.calibrate(rail, robot.isDriving()), F("power_zeroed"));
}

static inline void handleFan(const String &line) {
  if (Protocol::parseJsonBoolAfter(line, F("\"auto\":"), false)) {
    settingLive(SET_FAN_MODE, 0);
    g_power.setFanAuto();
    Protocol::sendOk(F("fan_auto"));
    return;
  }
  bool hasDuty = false;
  long duty = Protocol::parseJsonLongAfter(line, F("\"duty\":"), 0L, &hasDuty);
  if (!hasDuty || duty < 0 || duty > 100) { Protocol::sendErr(F("bad_duty")); return; }
  g_settings.put(SET_FAN_MODE, 1);
  g_settings.put(SET_FAN, duty);
  g_power.setFanDuty((uint8_t)duty);
  Protocol::sendOk(F("fan_manual"));
}

// Returns true when the command belonged to the power board (reply already sent).
static inline bool handlePowerCommand(const String &cmd, const String &line) {
  if (cmd == F("power_status")) {
    Print &out = Protocol::replyStream();
    out.print(F("{\"ok\":true,\"power\":"));
    writePowerJson(out, g_power.snapshot());
    Protocol::endJsonReply(out);
    return true;
  }
  if (cmd == F("power_rail"))   { handlePowerRail(line);  return true; }
  if (cmd == F("power_pi_off")) { handlePowerPiOff(line); return true; }
  if (cmd == F("power_cal"))    { handlePowerCal(line);   return true; }
  if (cmd == F("fan"))          { handleFan(line);        return true; }
  return false;
}

#endif // SENTRY_APP_POWER_COMMANDS_H
