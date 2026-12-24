#ifndef SENTRY_NET_ROBOT_STATE_H
#define SENTRY_NET_ROBOT_STATE_H

#include <Arduino.h>
#include <math.h>
#if defined(ARDUINO_ARCH_ESP32)
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>
#endif
#include "../xConfig.h"
#include "../app/xPowerTypes.h"
#include "../app/menu/xMenuTypes.h"

struct RobotData {
  float pitch = 0.0f;
  float roll = 0.0f;
  float ultra_cm = NAN;
  String last_rfid = "";
  String mode = "stand";
  bool estop = false;
  bool hb_timed_out = false;
  bool link_alive = false;
  bool avoid_enable = AVOID_ENABLE_DEFAULT;
  bool pca9685_ok = false;
  uint8_t pca_mode1 = 0;
  uint8_t pca_mode2 = 0;
  uint8_t pca_prescale = 0;
  uint16_t pca_pan_off = 0;
  bool overheat = false;
  bool stalled = false;
  uint32_t i2c_errors = 0;

  float pose[SERVO_COUNT_TOTAL] = {90.0f, 90.0f, 90.0f, 90.0f};
  int32_t stepper_pos[2] = {0, 0};
  float stepper_speed = 0.0f;
  float temps[DS18_SENSOR_COUNT] = {NAN, NAN, NAN, NAN, NAN, NAN, NAN, NAN};

  // Power board telemetry (PDB ADS1115 / PCF8574): see app/xPowerTypes.h
  PowerSnapshot power;

  // Onboard ESP32-S3 NeoPixel status
  String led_state = "booting";
  String led_label = "Booting";
  String led_color = "#00A8FF";
  uint8_t led_pin = STATUS_NEOPIXEL_PIN;
  uint8_t led_brightness = STATUS_NEOPIXEL_BRIGHTNESS;

  // ESP32-S3 diagnostics & Wi-Fi telemetry
  bool wifi_connected = false;
  bool wifi_ap_active = false;
  String wifi_ip = "";
  int32_t wifi_rssi = 0;
  uint32_t free_heap = 0;
  uint32_t psram_size = 0;
  uint32_t free_psram = 0;
  uint32_t cpu_mhz = 240;
  String reset_reason = "unknown";

  uint32_t last_update_ms = 0;
  uint32_t http_requests = 0;
  uint32_t cmd_errors = 0;
  uint32_t cmd_dropped = 0;
  uint32_t event_seq = 0;
  String last_event_json = "";
};

class RobotState {
public:
  void begin() {
#if defined(ARDUINO_ARCH_ESP32)
    if (!_mutex) _mutex = xSemaphoreCreateMutex();
#endif
  }

  void lock() {
#if defined(ARDUINO_ARCH_ESP32)
    if (_mutex) xSemaphoreTake(_mutex, portMAX_DELAY);
#endif
  }

  void unlock() {
#if defined(ARDUINO_ARCH_ESP32)
    if (_mutex) xSemaphoreGive(_mutex);
#endif
  }

  void publishSnapshot(const RobotData &snap) {
    lock();
    uint32_t httpReqs = _data.http_requests;
    uint32_t cmdErrs = _data.cmd_errors;
    uint32_t cmdDrop = _data.cmd_dropped;
    uint32_t evSeq = _data.event_seq;
    String lastEv = _data.last_event_json;
    bool wifiConn = _data.wifi_connected;
    bool apAct = _data.wifi_ap_active;
    String ip = _data.wifi_ip;
    int32_t rssi = _data.wifi_rssi;
    String rst = _data.reset_reason;

    _data = snap;
    _data.http_requests = httpReqs;
    _data.cmd_errors = cmdErrs;
    _data.cmd_dropped = cmdDrop;
    _data.event_seq = evSeq;
    _data.last_event_json = lastEv;
    _data.wifi_connected = wifiConn;
    _data.wifi_ap_active = apAct;
    _data.wifi_ip = ip;
    _data.wifi_rssi = rssi;
    if (_data.reset_reason == "unknown") _data.reset_reason = rst;
    _data.last_update_ms = millis();
    unlock();
  }

  void setWifiStatus(bool staConn, bool apActive, const String &ip, int32_t rssi) {
    lock();
    _data.wifi_connected = staConn;
    _data.wifi_ap_active = apActive;
    _data.wifi_ip = ip;
    _data.wifi_rssi = rssi;
    unlock();
  }

  // The few network values the LCD shows (get() would copy every String).
  struct Net { bool wifi, ap; int rssi; uint32_t requests, errors; char ip[16]; };
  Net net() {
    Net n;
    lock();
    n.wifi = _data.wifi_connected;
    n.ap = _data.wifi_ap_active;
    n.rssi = _data.wifi_rssi;
    n.requests = _data.http_requests;
    n.errors = _data.cmd_errors;
    strlcpy(n.ip, _data.wifi_ip.c_str(), sizeof(n.ip));
    unlock();
    return n;
  }

  // The LCD picture and the values behind the menu, for the web cockpit (GET /panel, GET /info).
  struct Panel { LcdFrame lcd; bool light = true; uint32_t settingsRev = 0; MenuData d; };
  void setPanel(const LcdFrame &f, bool light, uint32_t settingsRev, const MenuData &d) {
    lock();
    _panel.lcd = f;
    _panel.light = light;
    _panel.settingsRev = settingsRev;
    _panel.d = d;
    unlock();
  }
  void getPanel(Panel &out) {
    lock();
    out = _panel;
    unlock();
  }

  void setResetReason(const String &reason) {
    lock();
    _data.reset_reason = reason;
    unlock();
  }

  void recordEvent(const String &jsonLine) {
    lock();
    _data.event_seq++;
    _data.last_event_json = jsonLine;
    uint8_t slot = (uint8_t)(_data.event_seq % EVENT_RING);
    _ring[slot] = jsonLine;
    _ringSeq[slot] = _data.event_seq;
    unlock();
  }

  // Events with seq > since, oldest first (at most EVENT_RING). Returns the newest seq.
  uint32_t eventsSince(uint32_t since, String *out, uint32_t *seqs, uint8_t &count) {
    lock();
    uint32_t newest = _data.event_seq;
    uint32_t first = (newest > EVENT_RING && since < newest - EVENT_RING) ? newest - EVENT_RING : since;
    count = 0;
    for (uint32_t s = first + 1; s <= newest && count < EVENT_RING; ++s) {
      uint8_t slot = (uint8_t)(s % EVENT_RING);
      if (_ringSeq[slot] != s) continue;
      out[count] = _ring[slot];
      seqs[count++] = s;
    }
    unlock();
    return newest;
  }

  static constexpr uint8_t EVENT_RING = 16;

  void incHttpRequests() {
    lock();
    _data.http_requests++;
    unlock();
  }

  void incCmdErrors() {
    lock();
    _data.cmd_errors++;
    unlock();
  }

  void incCmdDropped() {
    lock();
    _data.cmd_dropped++;
    unlock();
  }

  RobotData get() {
    RobotData copy;
    lock();
    copy = _data;
    unlock();
    return copy;
  }

private:
  RobotData _data;
  Panel _panel;
  String _ring[EVENT_RING];
  uint32_t _ringSeq[EVENT_RING] = {0};
#if defined(ARDUINO_ARCH_ESP32)
  SemaphoreHandle_t _mutex{nullptr};
#endif
};

extern RobotState g_robotState;

#endif // SENTRY_NET_ROBOT_STATE_H
