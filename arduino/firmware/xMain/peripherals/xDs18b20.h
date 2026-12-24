// OneWire / DS18B20 helper for SentryBOT (ESP32-S3)
#ifndef SENTRY_PERIPHERALS_DS18B20_H
#define SENTRY_PERIPHERALS_DS18B20_H

#include <Arduino.h>
#include <string.h>
#include <strings.h>
#include "../xConfig.h"
#include "../xProtocol.h"

#if DS18_ENABLED
#include <OneWire.h>
#include <DallasTemperature.h>
#include "../app/xAlerts.h"
#if BUZZER_ENABLED
#include "xBuzzer.h"
extern BuzzerPair g_buzzer;
#endif

void publishEventLine(const String &jsonLine); // xMain.ino: serial + HTTP /events

class Ds18b20Manager {
public:
  void begin(uint8_t pin) {
    _pin = pin;
    _oneWire = new OneWire(_pin);
    _sensors = new DallasTemperature(_oneWire);
    _sensors->begin();
    // Non-blocking async conversions keep steppers & HTTP server glitch-free.
    _sensors->setWaitForConversion(false);

    static const char* const defNames[DS18_SENSOR_COUNT] = {"body", "driver", "right1", "right2", "left1", "left2", "head", "extra"};
    for (uint8_t i = 0; i < DS18_SENSOR_COUNT; i++) {
      _names[i] = defNames[i];
      _conv[i] = false;
      _have[i] = false;
      _temps[i] = NAN;
      _alertState[i] = false;
    }
    parseRomLabels();
    uint8_t total = enumerateBus();
    SERIAL_IO.print(F("{\"info\":\"ds18_init\",\"devices_found\":"));
    SERIAL_IO.print(total);
    SERIAL_IO.print(F(",\"ds18\":"));
    SERIAL_IO.print(_deviceCount);
    SERIAL_IO.print(F(",\"hp_id\":"));
    SERIAL_IO.print(_hpIdSeen ? F("true") : F("false"));
    SERIAL_IO.println('}');
#if PDB_HPID_ENABLED
    if (_hpIdSeen) readHpId();
#endif
    _state = DS18_IDLE;
    _lastPoll = millis();
    if (_deviceCount > 0) requestConversionAsync();
  }

  void update() {
    if (!_sensors) return;
    unsigned long now = millis();
    if (_state == DS18_HARVESTING) {
      harvestNext();
      if (_state == DS18_IDLE) _lastPoll = now;
      return;
    }
    if (_state == DS18_CONVERTING) {
      if ((long)(now - _convStartMs) >= (long)CONVERSION_WAIT_MS) {
        _state = DS18_HARVESTING;
        _harvestIdx = 0;
      }
      return;
    }
    if ((long)(now - _lastPoll) >= (long)DS18_POLL_MS) {
      if (!requestConversionAsync()) {
        _lastPoll = now;
      }
    }
  }

  // Start a conversion now if idle; results arrive over the next update() calls.
  void forceRead() {
    if (!_sensors || _state != DS18_IDLE) return;
    requestConversionAsync();
  }

  // True when an HP smart-pin ID chip (DS2502-like) answered the boot-time bus search.
  bool hpIdSeen() const { return _hpIdSeen; }
  const char* hpIdText() const { return _hpIdText; }

  float tempC(uint8_t idx) const { return (idx >= DS18_SENSOR_COUNT) ? NAN : _temps[idx]; }
  const char* name(uint8_t idx) const { return (idx >= DS18_SENSOR_COUNT) ? "" : _names[idx]; }
  bool present(uint8_t idx) const { return idx < DS18_SENSOR_COUNT && _have[idx]; }
  void rom(uint8_t idx, char out[17]) const { romHex(_addresses[idx % DS18_SENSOR_COUNT], out); }
  // Place chosen in the menu; name must be a string constant.
  void rename(uint8_t idx, const char *name) {
    if (idx >= DS18_SENSOR_COUNT) return;
    _names[idx] = name;
    _conv[idx] = isConverterName(name);
  }
  // XL4016 heat-sink probe on the PDB (label starts with DS18_CONV_PREFIX in DS18_ROM_LABELS).
  bool isConverter(uint8_t idx) const { return idx < DS18_SENSOR_COUNT && _conv[idx]; }

  bool hasOverheat() const {
    for (uint8_t i = 0; i < DS18_SENSOR_COUNT; i++) {
      if (_alertState[i]) return true;
    }
    return false;
  }

private:
  enum State : uint8_t { DS18_IDLE = 0, DS18_CONVERTING = 1, DS18_HARVESTING = 2 };
  static constexpr unsigned long CONVERSION_WAIT_MS = 750UL;

  bool requestConversionAsync() {
    if (!_sensors || _deviceCount <= 0) return false;
    _sensors->requestTemperatures();
    _convStartMs = millis();
    _state = DS18_CONVERTING;
    return true;
  }

  // One probe per call (~11 ms of 1-Wire traffic each) so the control loop never stalls on all eight.
  void harvestNext() {
    while (_harvestIdx < DS18_SENSOR_COUNT && !_have[_harvestIdx]) _harvestIdx++;
    if (_harvestIdx >= DS18_SENSOR_COUNT) {
      _state = DS18_IDLE;
      return;
    }
    harvestOne(_harvestIdx++);
  }

  void harvestOne(uint8_t i) {
    float t = _sensors->getTempC(_addresses[i]);
    if (t <= DEVICE_DISCONNECTED_C + 1.0f) t = NAN; // -127 = probe lost, never a temperature
    _temps[i] = t;
    SERIAL_IO.print(F("{\"event\":\"ds18_read\",\"sensor\":\""));
    SERIAL_IO.print(_names[i]);
    SERIAL_IO.print(F("\",\"temp_c\":"));
    if (isnan(t)) SERIAL_IO.print(F("null")); else SERIAL_IO.print(t, 2);
    SERIAL_IO.println('}');

    // A lost probe (NaN) never clears an active over-temperature alarm.
    float limit = _conv[i] ? PDB_CONV_WARN_C : DS18_OVERHEAT_C;
    if (!_alertState[i] && !isnan(t) && t >= limit) {
      triggerAlert(i, t);
    } else if (_alertState[i] && !isnan(t) && t < (limit - 2.0f)) {
      _alertState[i] = false;
      publishEventLine(String(F("{\"ok\":true,\"event\":\"ds18_cleared\",\"sensor\":\"")) + _names[i] + F("\"}"));
    }
  }

  void triggerAlert(uint8_t idx, float temp) {
    _alertState[idx] = true;
    const String where = String(F("Isi: ")) + _names[idx];
    pushAlert(where, 'e');
    showToast("ASIRI ISINMA", (where.substring(5) + ' ' + String(temp, 1) + 'C').c_str());
#if BUZZER_ENABLED
    g_buzzer.beepBoth(2000, 500);
#endif
    publishEventLine(String(F("{\"ok\":true,\"event\":\"sensor_alert\",\"type\":\"overheat\",\"sensor\":\"")) +
                     _names[idx] + F("\",\"temp_c\":") + String(temp, 2) + '}');

    emitNeopixelRequest(String(F("ALERT")), String(F("255,0,0")), 1);
  }

  static bool isConverterName(const char *name) { return strncmp(name, DS18_CONV_PREFIX, strlen(DS18_CONV_PREFIX)) == 0; }

  static bool isHpIdFamily(uint8_t family) {
    return family == PDB_HPID_FAMILY || family == PDB_HPID_FAMILY_ALT;
  }

  // Own search instead of DallasTemperature::getAddress(index): that index counts every
  // CRC-valid device, so the HP adapter ID chip (same bus since PDB Rev 2.4) would steal a slot.
  // Returns the number of devices on the bus; _deviceCount = temperature sensors in slots.
  // Labelled probes fill slots from the top, unlabelled ones from the bottom (positional names).
  uint8_t enumerateBus() {
    DeviceAddress addr;
    uint8_t total = 0, low = 0;
    int8_t high = DS18_SENSOR_COUNT - 1;
    _oneWire->reset_search();
    while (_oneWire->search(addr)) {
      if (OneWire::crc8(addr, 7) != addr[7]) continue;
      total++;
      if (isHpIdFamily(addr[0])) {
        memcpy(_hpAddr, addr, 8);
        _hpIdSeen = true;
        continue;
      }
      if (!_sensors->validFamily(addr) || (int)low > high) continue;
      const char *label = labelFor(addr);
      uint8_t slot = label ? (uint8_t)high-- : low++;
      memcpy(_addresses[slot], addr, 8);
      _have[slot] = true;
      if (label) {
        _names[slot] = label;
        _conv[slot] = isConverterName(label);
      }
      logProbe(slot);
    }
    _oneWire->reset_search();
    _deviceCount = 0;
    for (uint8_t i = 0; i < DS18_SENSOR_COUNT; i++) _deviceCount += _have[i] ? 1 : 0;
    return total;
  }

  static void romHex(const uint8_t *addr, char *out) {
    static const char hex[] = "0123456789ABCDEF";
    for (uint8_t i = 0; i < 8; i++) {
      out[2 * i] = hex[addr[i] >> 4];
      out[2 * i + 1] = hex[addr[i] & 0x0F];
    }
    out[16] = '\0';
  }

  // DS18_ROM_LABELS "ROMHEX=label;..." tokenised once into a static copy.
  void parseRomLabels() {
    static char buf[sizeof(DS18_ROM_LABELS)];
    strlcpy(buf, DS18_ROM_LABELS, sizeof(buf));
    _labelCount = 0;
    char *save = nullptr;
    for (char *tok = strtok_r(buf, ";", &save); tok && _labelCount < DS18_SENSOR_COUNT; tok = strtok_r(nullptr, ";", &save)) {
      char *eq = strchr(tok, '=');
      if (!eq || eq == tok || eq[1] == '\0') continue;
      *eq = '\0';
      _labelRom[_labelCount] = tok;
      _labelName[_labelCount++] = eq + 1;
    }
  }

  const char* labelFor(const uint8_t *addr) const {
    char hex[17];
    romHex(addr, hex);
    for (uint8_t i = 0; i < _labelCount; i++) {
      if (strcasecmp(hex, _labelRom[i]) == 0) return _labelName[i];
    }
    return nullptr;
  }

  void logProbe(uint8_t slot) const {
    char hex[17];
    romHex(_addresses[slot], hex);
    SERIAL_IO.print(F("{\"info\":\"ds18_probe\",\"slot\":"));
    SERIAL_IO.print((int)slot);
    SERIAL_IO.print(F(",\"rom\":\""));
    SERIAL_IO.print(hex);
    SERIAL_IO.print(F("\",\"name\":\""));
    SERIAL_IO.print(_names[slot]);
    SERIAL_IO.print(F("\",\"converter\":"));
    SERIAL_IO.print(_conv[slot] ? F("true") : F("false"));
    SERIAL_IO.println('}');
  }

  // DS2502 Read Memory (0xF0) from address 0x0000: the chip answers with a CRC8 of the
  // command + address, then streams its data memory. Logged once as printable ASCII.
  void readHpId() {
    const uint8_t cmd[3] = {0xF0, 0x00, 0x00};
    uint8_t mem[PDB_HPID_READ_BYTES];
    bool crcOk = false;
    if (_oneWire->reset()) {
      _oneWire->select(_hpAddr);
      _oneWire->write_bytes(cmd, sizeof(cmd));
      crcOk = (_oneWire->read() == OneWire::crc8(cmd, sizeof(cmd)));
      if (crcOk) _oneWire->read_bytes(mem, sizeof(mem));
      _oneWire->reset();
    }
    if (crcOk) printableText(mem, sizeof(mem), _hpIdText, sizeof(_hpIdText));
    SERIAL_IO.print(F("{\"info\":\"hp_id\",\"rom\":\""));
    for (uint8_t i = 0; i < 8; i++) {
      if (_hpAddr[i] < 0x10) SERIAL_IO.print('0');
      SERIAL_IO.print(_hpAddr[i], HEX);
    }
    SERIAL_IO.print(F("\",\"crc_ok\":"));
    SERIAL_IO.print(crcOk ? F("true") : F("false"));
    SERIAL_IO.print(F(",\"text\":\""));
    SERIAL_IO.print(_hpIdText);
    SERIAL_IO.println(F("\"}"));
  }

  // Printable runs joined by single spaces (blank EPROM 0xFF / binary fields dropped; JSON-safe).
  static void printableText(const uint8_t *src, size_t n, char *out, size_t outSz) {
    size_t o = 0;
    bool gap = false;
    for (size_t i = 0; i < n && o + 1 < outSz; ++i) {
      char c = (char)src[i];
      if (c < 0x20 || c > 0x7E || c == '"' || c == '\\') { gap = true; continue; }
      if (gap && o > 0) {
        if (o + 2 >= outSz) break;
        out[o++] = ' ';
      }
      out[o++] = c;
      gap = false;
    }
    out[o] = '\0';
  }

  const char* _labelRom[DS18_SENSOR_COUNT]{};
  const char* _labelName[DS18_SENSOR_COUNT]{};
  uint8_t _labelCount{0};
  bool _conv[DS18_SENSOR_COUNT]{};
  bool _hpIdSeen{false};
  DeviceAddress _hpAddr{};
  char _hpIdText[48]{};
  OneWire* _oneWire{nullptr};
  DallasTemperature* _sensors{nullptr};
  DeviceAddress _addresses[DS18_SENSOR_COUNT];
  bool _have[DS18_SENSOR_COUNT]{};
  bool _alertState[DS18_SENSOR_COUNT]{};
  const char* _names[DS18_SENSOR_COUNT]{};
  float _temps[DS18_SENSOR_COUNT]{};
  unsigned long _lastPoll{0};
  unsigned long _convStartMs{0};
  State _state{DS18_IDLE};
  uint8_t _harvestIdx{0};
  int _deviceCount{0};
  uint8_t _pin{255};
};

extern Ds18b20Manager g_ds18;

#endif // DS18_ENABLED

#endif // SENTRY_PERIPHERALS_DS18B20_H
