// Plays a text as morse on the buzzer (command "speech_play") without blocking the loop.
#ifndef SENTRY_APP_MORSE_H
#define SENTRY_APP_MORSE_H

#include <Arduino.h>
#include "xSettings.h"
#include "../peripherals/xBuzzer.h"

class MorsePlayer {
public:
  bool start(const String &text) {
    _pattern = encode(text);
    _pos = 0;
    _nextMs = millis();
    return _pattern.length() > 0;
  }

  void tick(BuzzerPair &buzzer, BuzzerOut out, uint16_t hz) {
    if (_pos >= _pattern.length() || (long)(millis() - _nextMs) < 0) return;
    const char c = _pattern[_pos++];
    unsigned long units = 2; // rest between letters (plus the one after every tone)
    if (c == '.' || c == '-') {
      units = (c == '.') ? 1 : 3;
      buzzer.beepOn(out, hz, (uint16_t)(units * UNIT_MS));
      units += 1;
    } else if (c == '/') units = 4;
    _nextMs = millis() + units * UNIT_MS;
  }

private:
  static constexpr unsigned long UNIT_MS = 90;

  static String encode(const String &text) {
    static const char *const TABLE[36] = {
      ".-", "-...", "-.-.", "-..", ".", "..-.", "--.", "....", "..", ".---", "-.-", ".-..", "--", "-.", "---", ".--.",
      "--.-", ".-.", "...", "-", "..-", "...-", ".--", "-..-", "-.--", "--..",
      "-----", ".----", "..---", "...--", "....-", ".....", "-....", "--...", "---..", "----."};
    String out;
    out.reserve(text.length() * 5 + 4);
    for (size_t i = 0; i < text.length(); ++i) {
      const char c = (char)toupper(text[i]);
      if (c >= 'A' && c <= 'Z') out += String(TABLE[c - 'A']) + ' ';
      else if (c >= '0' && c <= '9') out += String(TABLE[26 + c - '0']) + ' ';
      else out += '/';
    }
    return out;
  }

  String _pattern;
  size_t _pos{0};
  unsigned long _nextMs{0};
};

#endif // SENTRY_APP_MORSE_H
