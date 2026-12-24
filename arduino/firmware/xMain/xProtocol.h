#ifndef ROBOT_PROTOCOL_H
#define ROBOT_PROTOCOL_H

#include <Arduino.h>
#include <Wire.h>
#include <stdlib.h>
#include <math.h>
#if defined(ARDUINO_ARCH_AVR)
#include <avr/pgmspace.h>
#endif
#include "xConfig.h"

// Forward declaration so temperature alerts & cute sounds share one retry queue.
inline void emitNeopixelRequest(const String &name, const String &color = "", int iterations = 1);

// Lightweight in-memory Print sink used to capture synchronous /request command replies
// cleanly inside the FreeRTOS control task without touching Serial.
class StringPrint : public Print {
public:
  explicit StringPrint(size_t reserveBytes = 256) { _buf.reserve(reserveBytes); }
  size_t write(uint8_t c) override {
    if (_buf.length() < SERIAL_BUF_SIZE - 4) _buf += (char)c;
    return 1;
  }
  size_t write(const uint8_t *buffer, size_t size) override {
    if (!buffer || size == 0) return 0;
    size_t n = 0;
    while (n < size && _buf.length() < SERIAL_BUF_SIZE - 4) {
      _buf += (char)buffer[n++];
    }
    return n;
  }
  const String &str() const { return _buf; }
  void clear() { _buf = ""; }
private:
  String _buf;
};

class Protocol {
public:
  // Initialize shared I2C bus once with ESP32-S3 pins & timeout.
  static void beginWire() {
    if (wireInitialized) return;
#if defined(ARDUINO_ARCH_ESP32)
    Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN, I2C_FREQ_HZ);
    Wire.setTimeOut(I2C_WIRE_TIMEOUT_MS);
#else
    Wire.begin();
  #if defined(ARDUINO_ARCH_AVR)
    Wire.setWireTimeout((uint32_t)I2C_WIRE_TIMEOUT_MS * 1000UL, true);
  #endif
#endif
    wireInitialized = true;
  }

  static bool readLine(Stream &s, String &out) {
    while (s.available()) {
      char c = (char)s.read();
      if (c == '\r') continue;
      if (c == '\n') { out = buf; buf = ""; return true; }
      if (buf.length() < SERIAL_BUF_SIZE - 4) {
        buf += c;
      } else {
        buf = ""; // guard overflow
      }
    }
    return false;
  }

  // Reply destination redirection (Serial for USB CLI, StringPrint for HTTP /request)
  static void setReplyTarget(Print *target) {
    replyTarget = target ? target : static_cast<Print *>(&SERIAL_IO);
  }
  static Print &replyStream() {
    return replyTarget ? *replyTarget : static_cast<Print &>(SERIAL_IO);
  }

  struct ReplyScope {
    explicit ReplyScope(Print *target) : prev(replyTarget) { setReplyTarget(target); }
    ~ReplyScope() { replyTarget = prev; }
    Print *prev;
  };

  // Request sequence tracking so every synchronous reply echoes "seq"
  static void setRequestSeq(bool hasSeq, long seq) {
    hasCurrentSeq = hasSeq;
    currentSeq = seq;
  }
  static void clearRequestSeq() {
    hasCurrentSeq = false;
    currentSeq = -1;
  }
  struct SeqScope {
    SeqScope(bool hasSeq, long seq) { setRequestSeq(hasSeq, seq); }
    ~SeqScope() { clearRequestSeq(); }
  };

  static void writeSeqSuffix(Print &out) {
    if (hasCurrentSeq) {
      out.print(F(",\"seq\":"));
      out.print(currentSeq);
    }
  }
  static void writeSeqSuffix() { writeSeqSuffix(replyStream()); }

  static void endJsonReply(Print &out) {
    writeSeqSuffix(out);
    out.println('}');
  }
  static void endJsonReply() { endJsonReply(replyStream()); }

  static void sendOk(const String &msg = "") {
    Print &out = replyStream();
    out.print(F("{\"ok\":true"));
    if (msg.length()) {
      out.print(F(",\"msg\":\""));
      printEscaped(out, msg);
      out.print('"');
    }
    endJsonReply(out);
  }
  static void sendOk(const __FlashStringHelper *msg) {
    Print &out = replyStream();
    out.print(F("{\"ok\":true"));
    if (msg) {
      out.print(F(",\"msg\":\""));
      out.print(msg);
      out.print('"');
    }
    endJsonReply(out);
  }
  static void sendErr(const String &err) {
    Print &out = replyStream();
    out.print(F("{\"ok\":false,\"err\":\""));
    printEscaped(out, err);
    out.print('"');
    endJsonReply(out);
  }
  static void sendErr(const __FlashStringHelper *err) {
    Print &out = replyStream();
    out.print(F("{\"ok\":false,\"err\":\""));
    out.print(err);
    out.print('"');
    endJsonReply(out);
  }

  static void printEscaped(Print &out, const String &s) {
    for (size_t i = 0; i < s.length(); ++i) {
      char c = s[i];
      if (c == '"' || c == '\\') { out.print('\\'); out.print(c); }
      else if (c == '\n') out.print(F("\\n"));
      else if (c == '\r') out.print(F("\\r"));
      else if (c == '\t') out.print(F("\\t"));
      else out.print(c);
    }
  }

  static int findKey(const String &line, const __FlashStringHelper *key, int startFrom = 0, int maxEnd = -1) {
    if (!key || startFrom < 0 || startFrom >= (int)line.length()) return -1;
    const char *base = line.c_str();
#if defined(ARDUINO_ARCH_AVR)
    const char *hit = strstr_P(base + startFrom, (PGM_P)key);
#else
    const char *hit = strstr(base + startFrom, reinterpret_cast<const char *>(key));
#endif
    if (!hit) return -1;
    int pos = (int)(hit - base);
    if (maxEnd >= 0 && pos >= maxEnd) return -1;
    return pos;
  }

  static bool hasKey(const String &line, const __FlashStringHelper *key, int startFrom = 0, int maxEnd = -1) {
    return findKey(line, key, startFrom, maxEnd) >= 0;
  }

  static size_t flashKeyLen(const __FlashStringHelper *key) {
#if defined(ARDUINO_ARCH_AVR)
    return strlen_P((PGM_P)key);
#else
    return strlen(reinterpret_cast<const char *>(key));
#endif
  }

  static long parseJsonLongAfter(const String &line, const __FlashStringHelper *key, long defaultVal, bool *found = nullptr, int startFrom = 0, int maxEnd = -1) {
    int p = findKey(line, key, startFrom, maxEnd);
    if (p < 0) { if (found) *found = false; return defaultVal; }
    p += (int)flashKeyLen(key);
    const char *s = line.c_str() + p;
    while (*s == ' ' || *s == '\t') s++;
    char *endp = nullptr;
    long v = strtol(s, &endp, 10);
    if (endp == s) { if (found) *found = false; return defaultVal; }
    if (found) *found = true;
    return v;
  }

  static float parseJsonFloatAfter(const String &line, const __FlashStringHelper *key, float defaultVal, bool *found = nullptr, int startFrom = 0, int maxEnd = -1) {
    int p = findKey(line, key, startFrom, maxEnd);
    if (p < 0) { if (found) *found = false; return defaultVal; }
    p += (int)flashKeyLen(key);
    const char *s = line.c_str() + p;
    while (*s == ' ' || *s == '\t') s++;
    char *endp = nullptr;
    double v = strtod(s, &endp);
    if (endp == s || !isfinite(v)) { if (found) *found = false; return defaultVal; }
    if (found) *found = true;
    return (float)v;
  }

  static bool parseJsonBoolAfter(const String &line, const __FlashStringHelper *key, bool defaultVal, bool *found = nullptr, int startFrom = 0, int maxEnd = -1) {
    int p = findKey(line, key, startFrom, maxEnd);
    if (p < 0) { if (found) *found = false; return defaultVal; }
    p += (int)flashKeyLen(key);
    const char *s = line.c_str() + p;
    while (*s == ' ' || *s == '\t') s++;
    if (strncmp(s, "true", 4) == 0) { if (found) *found = true; return true; }
    if (strncmp(s, "false", 5) == 0) { if (found) *found = true; return false; }
    if (found) *found = false;
    return defaultVal;
  }

  static String parseJsonStringAfter(const String &line, const __FlashStringHelper *key, int startFrom = 0, int maxEnd = -1) {
    int p = findKey(line, key, startFrom, maxEnd);
    if (p < 0) return "";
    p += (int)flashKeyLen(key);
    while (p < (int)line.length() && (line[p] == ' ' || line[p] == '\t')) p++;
    if (p >= (int)line.length() || line[p] != '"') return "";
    p++;
    int e = line.indexOf('"', p);
    if (e < p || (maxEnd >= 0 && e > maxEnd)) return "";
    return line.substring(p, e);
  }

  static bool findObjectBounds(const String &line, const __FlashStringHelper *key, int &objStart, int &objEnd) {
    int p = findKey(line, key);
    if (p < 0) return false;
    int brace = line.indexOf('{', p + (int)flashKeyLen(key));
    if (brace < 0) return false;
    int depth = 0;
    bool inStr = false;
    for (int i = brace; i < (int)line.length(); ++i) {
      char c = line[i];
      if (c == '"' && (i == 0 || line[i - 1] != '\\')) inStr = !inStr;
      if (inStr) continue;
      if (c == '{') depth++;
      else if (c == '}') {
        depth--;
        if (depth == 0) {
          objStart = brace;
          objEnd = i + 1;
          return true;
        }
      }
    }
    return false;
  }

  // I2C error & timeout tracking (ESP32 TwoWire returns status == 5 on bus timeout)
  static void recordI2cError() { i2cErrors++; }
  static void recordWireStatus(uint8_t status) {
    if (status != 0) i2cErrors++;
    pollWireTimeout();
  }
  static void pollWireTimeout() {
#if defined(ARDUINO_ARCH_AVR) && defined(WIRE_HAS_TIMEOUT)
    if (Wire.getWireTimeoutFlag()) {
      Wire.clearWireTimeoutFlag();
      i2cErrors++;
    }
#endif
  }
  static uint32_t getI2cErrorCount() { return i2cErrors; }

  // Address-only probe shared by the LCD auto-scan and the power board drivers.
  static bool i2cProbe(uint8_t addr) {
    Wire.beginTransmission(addr);
    uint8_t st = Wire.endTransmission();
    pollWireTimeout();
    return st == 0;
  }

private:
  static String buf;
  static long currentSeq;
  static bool hasCurrentSeq;
  static uint32_t i2cErrors;
  static bool wireInitialized;
  static Print *replyTarget;
};

static inline String parseJsonStringAfter(const String &line, const char *key) {
  int p = line.indexOf(key);
  if (p < 0) return "";
  p += (int)strlen(key);
  int e = line.indexOf('"', p);
  if (e < p) return "";
  return line.substring(p, e);
}

#endif // ROBOT_PROTOCOL_H
