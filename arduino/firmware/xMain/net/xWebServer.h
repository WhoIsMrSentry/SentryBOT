#ifndef SENTRY_NET_WEB_SERVER_H
#define SENTRY_NET_WEB_SERVER_H

#include <Arduino.h>
#include <WiFi.h>
#include <ESPmDNS.h>
#include <WebServer.h>
#include <ArduinoJson.h>
#include <math.h>
#include <string.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/semphr.h>

#include "../xConfig.h"
#include "../index.h"
#include "xRobotState.h"

#if defined(ARDUINOJSON_VERSION_MAJOR) && ARDUINOJSON_VERSION_MAJOR >= 7
template <size_t N>
using SentryJsonDoc = JsonDocument;
inline JsonArray sentryCreateArray(JsonDocument &doc, const char *key) {
  return doc[key].to<JsonArray>();
}
#else
template <size_t N>
using SentryJsonDoc = StaticJsonDocument<N>;
inline JsonArray sentryCreateArray(JsonDocument &doc, const char *key) {
  return doc.createNestedArray(key);
}
#endif

// Command IPC message between HTTP /request-/send (Core 0) and realtime robot control (Core 1)
struct CmdRequestMsg {
  char line[SERIAL_BUF_SIZE];
  bool wantReply;
  QueueHandle_t replyQueue;
};

struct CmdReplyMsg {
  char json[SERIAL_BUF_SIZE];
};

class SentryWebServer {
public:
  void begin() {
    if (!_cmdQueue) {
      _cmdQueue = xQueueCreate(CMD_QUEUE_DEPTH, sizeof(CmdRequestMsg));
    }
    if (!_reqMutex) {
      _reqMutex = xSemaphoreCreateMutex();
    }
    if (!_syncReplyQueue) {
      _syncReplyQueue = xQueueCreate(1, sizeof(CmdReplyMsg));
    }

    WiFi.onEvent([this](WiFiEvent_t event, WiFiEventInfo_t info) {
      (void)info;
      if (event == ARDUINO_EVENT_WIFI_STA_GOT_IP) {
        _mdnsNeedsRefresh = true;
      } else if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
        _staLostSinceMs = millis();
      }
    });

    setupWiFi();
    setupHttp();
  }

  void tick() {
    _server.handleClient();
    if (HTTP_PORT != 80) {
      _serverCompat80.handleClient();
    }

    unsigned long now = millis();
    if (_mdnsNeedsRefresh && (WiFi.status() == WL_CONNECTED || _apActive)) {
      _mdnsNeedsRefresh = false;
      MDNS.end();
      _mdnsStarted = false;
      ensureMdnsStarted();
    }

    if (now - _lastWifiCheckMs >= 2000UL) {
      _lastWifiCheckMs = now;
      bool staConn = (WiFi.status() == WL_CONNECTED);
      if (staConn) {
        _staLostSinceMs = 0;
        if (!_mdnsStarted) ensureMdnsStarted();
      } else if (strlen(WIFI_SSID) > 0) {
        if (_staLostSinceMs == 0) _staLostSinceMs = now;
        // Enable fallback SoftAP if STA stays down >= 12s so Cockpit stays reachable
#if WIFI_AP_FALLBACK_ENABLED
        if (!_apActive && (now - _staLostSinceMs >= 12000UL)) {
          startSoftAp(true);
        }
#endif
        if (now - _lastReconnectMs >= 8000UL) {
          _lastReconnectMs = now;
          WiFi.disconnect(false, false);
          WiFi.begin(WIFI_SSID, WIFI_PASS);
        }
      }
      String ipStr = staConn ? WiFi.localIP().toString() : (_apActive ? WiFi.softAPIP().toString() : String(""));
      int32_t rssi = staConn ? WiFi.RSSI() : 0;
      g_robotState.setWifiStatus(staConn, _apActive, ipStr, rssi);
    }
  }

  QueueHandle_t cmdQueue() const { return _cmdQueue; }
  bool isStaConnected() const { return WiFi.status() == WL_CONNECTED; }
  bool isApActive() const { return _apActive; }
  bool isNetworkReady() const { return isStaConnected() || _apActive; }

private:
  WebServer _server{HTTP_PORT};
  WebServer _serverCompat80{80};
  QueueHandle_t _cmdQueue{nullptr};
  QueueHandle_t _syncReplyQueue{nullptr};
  SemaphoreHandle_t _reqMutex{nullptr};
  bool _mdnsStarted{false};
  volatile bool _mdnsNeedsRefresh{false};
  bool _apActive{false};
  unsigned long _lastWifiCheckMs{0};
  unsigned long _lastReconnectMs{0};
  unsigned long _staLostSinceMs{0};

  static bool constantTimeEquals(const String &a, const char *b) {
    size_t blen = b ? strlen(b) : 0;
    if (a.length() != blen) return false;
    uint8_t diff = 0;
    for (size_t i = 0; i < blen; i++) {
      diff |= (uint8_t)(a[i] ^ b[i]);
    }
    return diff == 0;
  }

  static bool checkBridgeAuth(WebServer &ctx) {
    const char *expected = BRIDGE_AUTH_TOKEN;
    if (!expected || expected[0] == '\0') return true;
    if (ctx.hasHeader("X-API-Key") && constantTimeEquals(ctx.header("X-API-Key"), expected)) {
      return true;
    }
    if (ctx.hasHeader("Authorization")) {
      String auth = ctx.header("Authorization");
      if (auth.startsWith("Bearer ") && constantTimeEquals(auth.substring(7), expected)) {
        return true;
      }
    }
    ctx.send(401, "application/json", "{\"ok\":false,\"error\":\"unauthorized\"}");
    return false;
  }

  static bool prepareCleanJsonLine(const String &raw, String &cleanLine, JsonDocument &reqDoc) {
    if (raw.length() == 0 || raw.length() >= SERIAL_BUF_SIZE - 4) return false;
    reqDoc.clear();
    DeserializationError err = deserializeJson(reqDoc, raw);
    if (err || !reqDoc.is<JsonObject>()) return false;

    cleanLine = "";
    serializeJson(reqDoc, cleanLine);
    if (cleanLine.length() == 0 || cleanLine.length() >= SERIAL_BUF_SIZE - 4) return false;
    if (cleanLine.indexOf('\n') >= 0 || cleanLine.indexOf('\r') >= 0) return false;
    return true;
  }

  void ensureMdnsStarted() {
    if (_mdnsStarted) return;
    if (!MDNS.begin(MDNS_HOSTNAME)) {
      SERIAL_IO.println(F("{\"warn\":\"mdns_init_failed\"}"));
      return;
    }
    _mdnsStarted = true;
    MDNS.addService("http", "tcp", HTTP_PORT);
    SERIAL_IO.print(F("{\"info\":\"mdns_ready\",\"host\":\""));
    SERIAL_IO.print(MDNS_HOSTNAME);
    SERIAL_IO.println(F(".local\"}"));
  }

  void startSoftAp(bool withSta) {
#if WIFI_AP_FALLBACK_ENABLED
    WiFi.mode(withSta ? WIFI_AP_STA : WIFI_AP);
    bool apOk = (strlen(WIFI_AP_PASS) >= 8)
        ? WiFi.softAP(WIFI_AP_SSID, WIFI_AP_PASS)
        : WiFi.softAP(WIFI_AP_SSID);
    _apActive = apOk;
    if (apOk) {
      ensureMdnsStarted();
      g_robotState.setWifiStatus(WiFi.status() == WL_CONNECTED, true,
                                 (WiFi.status() == WL_CONNECTED) ? WiFi.localIP().toString() : WiFi.softAPIP().toString(),
                                 (WiFi.status() == WL_CONNECTED) ? WiFi.RSSI() : 0);
      SERIAL_IO.print(F("{\"info\":\"wifi_ap_ready\",\"ssid\":\""));
      SERIAL_IO.print(WIFI_AP_SSID);
      SERIAL_IO.print(F("\",\"ip\":\""));
      SERIAL_IO.print(WiFi.softAPIP().toString());
      SERIAL_IO.println(F("\"}"));
    }
#else
    (void)withSta;
#endif
  }

  void setupWiFi() {
    bool haveSsid = (strlen(WIFI_SSID) > 0);
    WiFi.persistent(false);
    WiFi.setSleep(false);
    WiFi.setAutoReconnect(true);
    if (haveSsid) {
      WiFi.mode(WIFI_STA);
      WiFi.begin(WIFI_SSID, WIFI_PASS);

      int retry = 0;
      const int MAX_RETRY = 16; // ~8 seconds max boot wait
      while (WiFi.status() != WL_CONNECTED && retry < MAX_RETRY) {
        delay(500);
        retry++;
      }

      if (WiFi.status() == WL_CONNECTED) {
        ensureMdnsStarted();
        g_robotState.setWifiStatus(true, false, WiFi.localIP().toString(), WiFi.RSSI());
        SERIAL_IO.print(F("{\"info\":\"wifi_connected\",\"ip\":\""));
        SERIAL_IO.print(WiFi.localIP().toString());
        SERIAL_IO.println(F("\"}"));
        return;
      }
      SERIAL_IO.println(F("{\"warn\":\"wifi_sta_timeout\"}"));
    } else {
      SERIAL_IO.println(F("{\"info\":\"wifi_ssid_empty\"}"));
    }

    startSoftAp(haveSsid);
  }

  void setupHttp() {
    registerRoutes(_server);
    _server.begin();
    SERIAL_IO.print(F("{\"info\":\"http_ready\",\"port\":"));
    SERIAL_IO.print(HTTP_PORT);
    SERIAL_IO.println('}');

    if (HTTP_PORT != 80) {
      registerRoutes(_serverCompat80);
      _serverCompat80.begin();
    }
  }

  void registerRoutes(WebServer &s) {
    const char *authHeaders[] = {"X-API-Key", "Authorization"};
    s.collectHeaders(authHeaders, 2);
    s.on("/", HTTP_GET, [this, &s]() { handleRoot(s); });
    s.on("/send", HTTP_POST, [this, &s]() { handleSend(s); });
    s.on("/request", HTTP_POST, [this, &s]() { handleRequest(s); });
    s.on("/led", HTTP_POST, [this, &s]() { handleLed(s); });
    s.on("/healthz", HTTP_GET, [this, &s]() { handleHealthz(s); });
    s.on("/state", HTTP_GET, [this, &s]() { handleState(s); });
  }

  void handleRoot(WebServer &ctx) {
    ctx.send(200, "text/html; charset=utf-8", INDEX_HTML);
  }

  void handleSend(WebServer &ctx) {
    if (!checkBridgeAuth(ctx)) return;
    g_robotState.incHttpRequests();
    if (!ctx.hasArg("plain")) {
      ctx.send(400, "application/json", "{\"ok\":false,\"error\":\"no payload\"}");
      return;
    }

    SentryJsonDoc<512> reqDoc;
    String cleanLine;
    if (!prepareCleanJsonLine(ctx.arg("plain"), cleanLine, reqDoc)) {
      g_robotState.incCmdErrors();
      ctx.send(400, "application/json", "{\"ok\":false,\"error\":\"invalid_json\"}");
      return;
    }

    CmdRequestMsg msg{};
    strlcpy(msg.line, cleanLine.c_str(), sizeof(msg.line));
    msg.wantReply = false;
    msg.replyQueue = nullptr;
    if (!_cmdQueue || xQueueSend(_cmdQueue, &msg, pdMS_TO_TICKS(50)) != pdTRUE) {
      g_robotState.incCmdDropped();
      ctx.send(503, "application/json", "{\"ok\":false,\"error\":\"cmd_queue_full\"}");
      return;
    }

    ctx.send(200, "application/json", "{\"ok\":true}");
  }

  void handleRequest(WebServer &ctx) {
    if (!checkBridgeAuth(ctx)) return;
    g_robotState.incHttpRequests();
    if (!ctx.hasArg("plain")) {
      ctx.send(400, "application/json", "{\"ok\":false,\"error\":\"no payload\"}");
      return;
    }

    SentryJsonDoc<512> reqDoc;
    String cleanLine;
    if (!prepareCleanJsonLine(ctx.arg("plain"), cleanLine, reqDoc)) {
      g_robotState.incCmdErrors();
      ctx.send(400, "application/json", "{\"ok\":false,\"error\":\"invalid_json\"}");
      return;
    }

    executeSyncCommand(ctx, cleanLine);
  }

  void handleLed(WebServer &ctx) {
    if (!checkBridgeAuth(ctx)) return;
    g_robotState.incHttpRequests();
    if (!ctx.hasArg("plain")) {
      ctx.send(400, "application/json", "{\"ok\":false,\"error\":\"no payload\"}");
      return;
    }

    SentryJsonDoc<256> reqDoc;
    DeserializationError err = deserializeJson(reqDoc, ctx.arg("plain"));
    if (err || !reqDoc.is<JsonObject>()) {
      ctx.send(400, "application/json", "{\"ok\":false,\"error\":\"invalid_json\"}");
      return;
    }
    reqDoc["cmd"] = "status_led";
    String cleanLine;
    serializeJson(reqDoc, cleanLine);
    executeSyncCommand(ctx, cleanLine);
  }

  void executeSyncCommand(WebServer &ctx, const String &cleanLine) {
    unsigned long timeoutMs = 1500;
    if (ctx.hasArg("timeout")) {
      float sec = ctx.arg("timeout").toFloat();
      if (sec > 0.0f) {
        timeoutMs = (unsigned long)constrain(lroundf(sec * 1000.0f), 50L, 12000L);
      }
    } else if (ctx.hasArg("timeout_ms")) {
      long ms = ctx.arg("timeout_ms").toInt();
      if (ms > 0) {
        timeoutMs = (unsigned long)constrain(ms, 50L, 12000L);
      }
    }

    if (!_cmdQueue || !_reqMutex || !_syncReplyQueue) {
      ctx.send(503, "application/json", "{\"ok\":false,\"error\":\"ipc_not_ready\"}");
      return;
    }

    if (xSemaphoreTake(_reqMutex, pdMS_TO_TICKS(timeoutMs)) != pdTRUE) {
      ctx.send(503, "application/json", "{\"ok\":false,\"error\":\"request_busy\"}");
      return;
    }

    xQueueReset(_syncReplyQueue);
    CmdRequestMsg msg{};
    strlcpy(msg.line, cleanLine.c_str(), sizeof(msg.line));
    msg.wantReply = true;
    msg.replyQueue = _syncReplyQueue;

    if (xQueueSend(_cmdQueue, &msg, pdMS_TO_TICKS(100)) != pdTRUE) {
      g_robotState.incCmdDropped();
      xSemaphoreGive(_reqMutex);
      ctx.send(503, "application/json", "{\"ok\":false,\"error\":\"cmd_queue_full\"}");
      return;
    }

    CmdReplyMsg reply{};
    bool got = (xQueueReceive(_syncReplyQueue, &reply, pdMS_TO_TICKS(timeoutMs)) == pdTRUE);
    xSemaphoreGive(_reqMutex);

    if (!got) {
      ctx.send(504, "application/json", "{\"ok\":false,\"error\":\"timeout_waiting_for_controller\"}");
      return;
    }

    ctx.send(200, "application/json", reply.json);
  }

  void handleHealthz(WebServer &ctx) {
    RobotData st = g_robotState.get();
    bool netOk = st.wifi_connected || st.wifi_ap_active;

    SentryJsonDoc<512> doc;
    doc["ok"] = netOk && !st.estop;
    doc["wifi"] = st.wifi_connected;
    doc["ap"] = st.wifi_ap_active;
    doc["ip"] = st.wifi_ip;
    doc["link"] = st.link_alive;
    doc["link_alive"] = st.link_alive;
    doc["estop"] = st.estop;
    doc["hb_timed_out"] = st.hb_timed_out;
    doc["pca9685_ok"] = st.pca9685_ok;
    doc["servo_pca9685"] = (bool)SERVO_USE_PCA9685;
    doc["board"] = ROBOT_BOARD_NAME;
    doc["fw"] = ROBOT_FW_NAME;
    doc["fw_ver"] = ROBOT_FW_VERSION;
    doc["led_state"] = st.led_state;
    doc["led_label"] = st.led_label;
    doc["led_color"] = st.led_color;
    doc["led_pin"] = st.led_pin;
    doc["i2c_errors"] = st.i2c_errors;
    doc["uptime_ms"] = (uint32_t)millis();
    doc["last_update_ms"] = st.last_update_ms;
    doc["free_heap"] = st.free_heap;
    doc["psram_size"] = st.psram_size;
    doc["free_psram"] = st.free_psram;
    doc["cpu_mhz"] = st.cpu_mhz;
    doc["reset_reason"] = st.reset_reason;
    doc["http_requests"] = st.http_requests;
    doc["cmd_errors"] = st.cmd_errors;
    doc["cmd_dropped"] = st.cmd_dropped;
    doc["rssi"] = st.wifi_rssi;

    String response;
    serializeJson(doc, response);
    ctx.send(200, "application/json", response);
  }

  void handleState(WebServer &ctx) {
    RobotData st = g_robotState.get();

    SentryJsonDoc<1536> doc;
    doc["ok"] = !st.estop || st.wifi_connected || st.wifi_ap_active;
    doc["link_alive"] = st.link_alive;
    doc["hb_timed_out"] = st.hb_timed_out;
    doc["uptime_ms"] = (uint32_t)millis();
    doc["last_update_ms"] = st.last_update_ms;
    doc["mode"] = st.mode;
    doc["estop"] = st.estop;
    doc["servo_pca9685"] = (bool)SERVO_USE_PCA9685;
    doc["servo_pan_pin"] = (int)PIN_PAN;
    doc["servo_tilt_pin"] = (int)PIN_TILT;
    doc["pca9685_ok"] = st.pca9685_ok;
    doc["pca_mode1"] = st.pca_mode1;
    doc["pca_mode2"] = st.pca_mode2;
    doc["pca_prescale"] = st.pca_prescale;
    doc["pca_pan_off"] = st.pca_pan_off;
    doc["avoid_enable"] = st.avoid_enable;
    doc["overheat"] = st.overheat;
    doc["stalled"] = st.stalled;
    doc["i2c_errors"] = st.i2c_errors;
    doc["pitch"] = roundf(st.pitch * 100.0f) / 100.0f;
    doc["roll"] = roundf(st.roll * 100.0f) / 100.0f;
    if (isnan(st.ultra_cm)) doc["ultra_cm"] = nullptr;
    else doc["ultra_cm"] = roundf(st.ultra_cm * 10.0f) / 10.0f;
    doc["rfid"] = st.last_rfid;

    JsonArray poseArr = sentryCreateArray(doc, "pose");
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) poseArr.add((int)roundf(st.pose[i]));

    JsonArray stepArr = sentryCreateArray(doc, "stepper_pos");
    for (int i = 0; i < 2; i++) stepArr.add(st.stepper_pos[i]);
    doc["stepper_speed"] = roundf(st.stepper_speed * 10.0f) / 10.0f;

    JsonArray tempArr = sentryCreateArray(doc, "temps");
    for (int i = 0; i < DS18_SENSOR_COUNT; i++) {
      if (isnan(st.temps[i])) tempArr.add(nullptr);
      else tempArr.add(roundf(st.temps[i] * 10.0f) / 10.0f);
    }

    doc["board"] = ROBOT_BOARD_NAME;
    doc["fw_ver"] = ROBOT_FW_VERSION;
    doc["led_state"] = st.led_state;
    doc["led_label"] = st.led_label;
    doc["led_color"] = st.led_color;
    doc["led_pin"] = st.led_pin;
    doc["led_brightness"] = st.led_brightness;

    doc["wifi_connected"] = st.wifi_connected;
    doc["wifi_ap_active"] = st.wifi_ap_active;
    doc["wifi_ip"] = st.wifi_ip;
    doc["wifi_rssi"] = st.wifi_rssi;
    doc["free_heap"] = st.free_heap;
    doc["psram_size"] = st.psram_size;
    doc["free_psram"] = st.free_psram;
    doc["cpu_mhz"] = st.cpu_mhz;
    doc["reset_reason"] = st.reset_reason;
    doc["event_seq"] = st.event_seq;
    doc["last_event"] = st.last_event_json;

    String response;
    serializeJson(doc, response);
    ctx.send(200, "application/json", response);
  }
};

extern SentryWebServer g_webServer;

#endif // SENTRY_NET_WEB_SERVER_H
