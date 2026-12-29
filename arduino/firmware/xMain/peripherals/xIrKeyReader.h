#ifndef SENTRY_PERIPHERALS_IR_KEY_READER_H
#define SENTRY_PERIPHERALS_IR_KEY_READER_H

#include <Arduino.h>
#include <Preferences.h>
#include "../xConfig.h"

// Order of LEARN_KEYS (app/menu/xMenuTypes.h).
static const char *const IR_KEY_NAMES[] = {
  "OK", "UP", "DOWN", "LEFT", "RIGHT", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "*", "#"};
static constexpr uint8_t IR_KEY_COUNT = sizeof(IR_KEY_NAMES) / sizeof(IR_KEY_NAMES[0]);

static inline bool isIrKeyStr(const String &k) {
  for (const char *n : IR_KEY_NAMES) if (k == n) return true;
  return false;
}

#if IR_HW_ENABLED
// Requires Arduino Library: IRremote (v4+); disable LED feedback so GPIO 48 NeoPixel stays untouched
#ifndef NO_LED_FEEDBACK_CODE
#define NO_LED_FEEDBACK_CODE
#endif
#include <IRremote.hpp>

struct IrEvent {
  const char *key;  // one of IR_KEY_NAMES or "UNKNOWN"
  uint32_t code;    // raw 32-bit code (0 for a repeat)
  bool repeat;      // the last key is still held
};

class IrKeyReader {
public:
  void begin(uint8_t pin) {
    IrReceiver.begin(pin, DISABLE_LED_FEEDBACK);
    loadCodes();
  }

  // Held keys send a short repeat frame every ~110 ms; it counts only right after its key.
  bool poll(IrEvent &e, unsigned long now) {
    if (!IrReceiver.decode()) return false;
    const bool repeat = (IrReceiver.decodedIRData.flags & IRDATA_FLAGS_IS_REPEAT) != 0;
    const uint32_t code = IrReceiver.decodedIRData.decodedRawData;
    IrReceiver.resume();
    if (repeat) {
      if (!_last || (unsigned long)(now - _lastMs) > REPEAT_WINDOW_MS) return false;
      _lastMs = now;
      e = {_last, 0, true};
      return true;
    }
    if (code == 0) return false;
    _last = nameOf(code);
    _lastMs = now;
    e = {_last ? _last : "UNKNOWN", code, false};
    return true;
  }

  // A taught remote is stored completely or not at all.
  void saveCodes(const uint32_t codes[IR_KEY_COUNT]) {
    memcpy(_codes, codes, sizeof(_codes));
    Preferences p;
    if (!p.begin("sentryir", false)) return;
    p.putBytes("codes", _codes, sizeof(_codes));
    p.end();
  }

private:
  static constexpr unsigned long REPEAT_WINDOW_MS = 250;

  void loadCodes() {
    Preferences p;
    if (!p.begin("sentryir", true)) return;
    if (p.getBytesLength("codes") == sizeof(_codes)) p.getBytes("codes", _codes, sizeof(_codes));
    p.end();
  }

  const char *nameOf(uint32_t code) const {
    for (uint8_t i = 0; i < IR_KEY_COUNT; ++i) if (_codes[i] == code) return IR_KEY_NAMES[i];
    return nullptr;
  }

  // Default: the 17-key NEC remote of the kit, replaced by "Kumanda ogret".
  uint32_t _codes[IR_KEY_COUNT] = {
    0xE31CFF00UL, 0xE718FF00UL, 0xAD52FF00UL, 0xF708FF00UL, 0xA55AFF00UL, 0xBA45FF00UL, 0xB946FF00UL, 0xB847FF00UL, 0xBB44FF00UL,
    0xBF40FF00UL, 0xBC43FF00UL, 0xF807FF00UL, 0xEA15FF00UL, 0xF609FF00UL, 0xE619FF00UL, 0xE916FF00UL, 0xF20DFF00UL};
  const char *_last{nullptr};
  unsigned long _lastMs{0};
};
#endif

#endif // SENTRY_PERIPHERALS_IR_KEY_READER_H
