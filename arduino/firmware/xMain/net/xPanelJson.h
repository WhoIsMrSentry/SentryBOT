// JSON for the web cockpit, made from the same data as the LCD pages.
// GET /panel: the live part (polled several times a second). GET /info: lists and counters.
#ifndef SENTRY_NET_PANEL_JSON_H
#define SENTRY_NET_PANEL_JSON_H

#include <Arduino.h>
#include <ArduinoJson.h>
#include <WebServer.h>
#include "xRobotState.h"

extern RobotState g_robotState;

static inline float round1(float v) { return roundf(v * 10.0f) / 10.0f; } // NAN becomes null in the JSON

static inline void sendJson(WebServer &ctx, const JsonDocument &doc) {
  String out;
  serializeJson(doc, out);
  ctx.send(200, "application/json", out);
}

template <typename T, size_t N>
static inline void addList(JsonDocument &doc, const char *key, const T (&v)[N]) {
  JsonArray a = doc[key].to<JsonArray>();
  for (const T &x : v) a.add(x);
}

// Bytes >= 0x80 are the menu's own glyphs, so a row travels as hex.
static inline void addLcd(JsonDocument &doc, const LcdFrame &f) {
  JsonArray rows = doc["lcd"].to<JsonArray>();
  for (uint8_t r = 0; r < LCD_H; ++r) {
    char hex[2 * LCD_W + 1];
    for (uint8_t c = 0; c < LCD_W; ++c) snprintf(hex + 2 * c, 3, "%02x", (uint8_t)f.row[r][c]);
    rows.add(hex);
  }
}

static inline void sendPanel(WebServer &ctx, RobotState::Panel &p) {
  g_robotState.getPanel(p);
  const MenuData &d = p.d;
  JsonDocument doc;
  addLcd(doc, p.lcd);
  doc["light"] = p.light;
  doc["rev"] = p.settingsRev;
  doc["alarms"] = d.alarmSeq;
  doc["estop"] = d.estop;
  doc["why"] = d.estopWhy;
  doc["button"] = d.estopButton;
  doc["sit"] = d.sit;
  doc["driving"] = d.driving;
  doc["lock"] = d.driveLock;
  addList(doc, "want", d.wantSps);
  addList(doc, "real", d.realSps);
  addList(doc, "pos", d.pos);
  doc["pan"] = round1(d.pan);
  doc["tilt"] = round1(d.tilt);
  doc["laser"] = d.laser;
  doc["cm"] = round1(d.cm);
  doc["imu"] = d.imuOk;
  doc["pitch"] = round1(d.pitch);
  doc["roll"] = round1(d.roll);
  JsonArray t = doc["temps"].to<JsonArray>();
  for (float v : d.temps) t.add(round1(v));
  doc["board"] = d.powerBoard;
  doc["src"] = (uint8_t)d.source;
  doc["soc"] = round1(d.soc);
  doc["v"] = roundf(d.volts * 100.0f) / 100.0f;
  doc["i_in"] = round1(d.ampIn);
  doc["i_motor"] = round1(d.ampMotor);
  doc["i_pi"] = round1(d.ampPi);
  doc["i_5v"] = round1(d.amp5v);
  doc["tte"] = d.tteMin;
  doc["motor"] = d.railMotor;
  doc["pi"] = d.railPi;
  doc["pi_off"] = d.piOffS;
  addList(doc, "fuse", d.fuseOk);
  doc["fan"] = d.fan;
  doc["wifi"] = d.wifi;
  doc["rssi"] = d.rssi;
  doc["link"] = d.piAlive;
  char clock[6] = "";
  if (d.hour >= 0) snprintf(clock, sizeof(clock), "%02u:%02u", (unsigned)d.hour % 100, (unsigned)d.minute % 100);
  doc["time"] = clock;
  doc["job"] = d.job;
  doc["progress"] = round1(d.jobProgress * 100.0f);
  doc["learn"] = d.learnStep;
  doc["test"] = d.testResult;
  sendJson(ctx, doc);
}

static inline void sendInfo(WebServer &ctx, RobotState::Panel &p) {
  g_robotState.getPanel(p);
  const MenuData &d = p.d;
  JsonDocument doc;
  doc["fw"] = d.version;
  doc["uptime"] = d.uptimeS;
  doc["boot"] = d.bootReason;
  doc["cpu"] = round1(d.cpuC);
  doc["heap_k"] = d.heapK;
  doc["psram_k"] = d.psramK;
  doc["i2c_errors"] = d.i2cErrors;
  doc["requests"] = d.piCommands;
  doc["errors"] = d.piErrors;
  doc["total_s"] = d.totalS;
  doc["turns"] = d.totalTurns;
  doc["meters"] = round1(d.totalMeters);
  doc["stops"] = d.stopCount;
  doc["ssid"] = d.ssid;
  doc["ip"] = d.ip;
  doc["host"] = d.host;
  doc["pi_age"] = round1(d.piAgeS);
  JsonArray zones = doc["zones"].to<JsonArray>();
  for (const ZoneName &z : ZONE_NAMES) zones.add(z.key);
  JsonArray probes = doc["probes"].to<JsonArray>();
  for (uint8_t i = 0; i < MENU_ZONES; ++i) {
    if (!d.probe[i]) continue;
    JsonObject o = probes.add<JsonObject>();
    o["slot"] = i;
    o["zone"] = d.zone[i];
    o["id"] = d.probeId[i];
  }
  JsonArray cards = doc["cards"].to<JsonArray>();
  for (const auto &c : d.cards) if (c[0]) cards.add(c);
  JsonObject air = doc["air"].to<JsonObject>();
  air["c"] = round1(d.airC);
  air["rh"] = round1(d.airRh);
  air["hpa"] = round1(d.airHpa);
  doc["tof"] = round1(d.tofCm);
  doc["heading"] = round1(d.heading);
  JsonArray alarms = doc["alarms"].to<JsonArray>();
  for (uint8_t i = 0; i < d.alarmCount; ++i) {
    const char kind[2] = {d.alarms[i].kind, '\0'};
    JsonArray a = alarms.add<JsonArray>();
    a.add(d.alarms[i].time);
    a.add(d.alarms[i].text);
    a.add(kind);
  }
  sendJson(ctx, doc);
}

#endif // SENTRY_NET_PANEL_JSON_H
