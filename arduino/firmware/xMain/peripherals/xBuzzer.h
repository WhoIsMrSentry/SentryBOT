#ifndef SENTRY_PERIPHERALS_BUZZER_H
#define SENTRY_PERIPHERALS_BUZZER_H

#include <Arduino.h>
#include "../xConfig.h"

#if defined(ARDUINO_ARCH_AVR)
#include <avr/pgmspace.h>
#endif

#if BUZZER_ENABLED

#if IR_HW_ENABLED && BUZZER_USE_TONE && BUZZER_REINIT_IR_AFTER_TONE
#define NO_LED_FEEDBACK_CODE
#include <IRremote.hpp>
#endif

enum BuzzerOut : uint8_t {
  BUZZER_OUT_LOUD = 0,
  BUZZER_OUT_QUIET = 1,
};

class BuzzerPair {
public:
  void begin(uint8_t loudPin, uint8_t quietPin) {
    _loud = loudPin;
    _quiet = quietPin;
    pinMode(_loud, OUTPUT);
    pinMode(_quiet, OUTPUT);
    digitalWrite(_loud, LOW);
    digitalWrite(_quiet, LOW);
#if defined(ARDUINO_ARCH_ESP32) && BUZZER_USE_TONE
    initEsp32Ledc();
#endif
    stop();
  }

  void update() {
#if defined(ARDUINO_ARCH_ESP32) && BUZZER_USE_TONE
    unsigned long now = millis();
    for (int ch = 0; ch < 2; ++ch) {
      if (_chanActive[ch] && _chanUntilMs[ch] != 0xFFFFFFFFUL) {
        if ((long)(now - _chanUntilMs[ch]) >= 0) {
          stopEspChannel(ch);
        }
      }
    }
#elif !(BUZZER_USE_TONE && !(IR_HW_ENABLED && BUZZER_DISABLE_TONE_WHEN_IR))
    if (_activeMask != 0) {
      unsigned long now = millis();
      if ((long)(now - _activeUntilMs) >= 0) {
        if (_activeMask & 0x01) digitalWrite(_loud, LOW);
        if (_activeMask & 0x02) digitalWrite(_quiet, LOW);
        _activeMask = 0;
        _activeUntilMs = 0;
      }
    }
#endif

#if IR_HW_ENABLED && BUZZER_USE_TONE && BUZZER_REINIT_IR_AFTER_TONE
    if (_irReinitAtMs != 0) {
      unsigned long now2 = millis();
      if ((long)(now2 - _irReinitAtMs) >= 0) {
        IrReceiver.begin(IR_PIN, DISABLE_LED_FEEDBACK);
        _irReinitAtMs = 0;
      }
    }
#endif
  }

  void setMuted(bool on) { _muted = on; if (on) stop(); }
  void setBoth(bool on) { _both = on; }

  void beepOn(BuzzerOut out, uint16_t freqHz = 2200, uint16_t ms = 60) {
    if (_muted) return;
    if (_both) { beepBoth(freqHz, ms); return; }
    uint8_t pin = selectPin(out);
    if (pin == 255) return;

#if defined(ARDUINO_ARCH_ESP32) && BUZZER_USE_TONE
    int chIdx = (out == BUZZER_OUT_LOUD) ? 0 : 1;
    playEspChannel(chIdx, freqHz, ms);
#elif BUZZER_USE_TONE && !(IR_HW_ENABLED && BUZZER_DISABLE_TONE_WHEN_IR)
    if (ms == 0) tone(pin, freqHz);
    else tone(pin, freqHz, ms);
#if IR_HW_ENABLED && BUZZER_REINIT_IR_AFTER_TONE
    unsigned long target = millis() + (unsigned long)ms + 5UL;
    if (_irReinitAtMs == 0 || (long)(target - _irReinitAtMs) > 0) {
      _irReinitAtMs = target;
    }
#endif
#else
    if (_activeMask != 0) {
      if (_activeMask & 0x01) digitalWrite(_loud, LOW);
      if (_activeMask & 0x02) digitalWrite(_quiet, LOW);
    }
    digitalWrite(pin, HIGH);
    _activeMask = (pin == _loud) ? 0x01 : 0x02;
    _activeUntilMs = (ms == 0) ? 0xFFFFFFFFUL : (millis() + (unsigned long)ms);
#endif
  }

  // On ESP32-S3 independent LEDC hardware channels drive both buzzers simultaneously!
  void beepBoth(uint16_t freqHz = 2200, uint16_t ms = 60) {
    if (_muted || (_loud == 255 && _quiet == 255)) return;
#if defined(ARDUINO_ARCH_ESP32) && BUZZER_USE_TONE
    if (_loud != 255) playEspChannel(0, freqHz, ms);
    if (_quiet != 255) playEspChannel(1, freqHz, ms);
#elif BUZZER_USE_TONE && !(IR_HW_ENABLED && BUZZER_DISABLE_TONE_WHEN_IR)
  #if defined(ARDUINO_ARCH_AVR)
    uint8_t primaryPin = (_loud != 255) ? _loud : _quiet;
    if (ms == 0) tone(primaryPin, freqHz); else tone(primaryPin, freqHz, ms);
  #else
    if (_loud != 255) { if (ms == 0) tone(_loud, freqHz); else tone(_loud, freqHz, ms); }
    if (_quiet != 255) { if (ms == 0) tone(_quiet, freqHz); else tone(_quiet, freqHz, ms); }
  #endif
#else
    if (_activeMask != 0) {
      if (_activeMask & 0x01) digitalWrite(_loud, LOW);
      if (_activeMask & 0x02) digitalWrite(_quiet, LOW);
    }
    if (_loud != 255) digitalWrite(_loud, HIGH);
    if (_quiet != 255) digitalWrite(_quiet, HIGH);
    _activeMask = 0x03;
    _activeUntilMs = (ms == 0) ? 0xFFFFFFFFUL : (millis() + (unsigned long)ms);
#endif
  }

  void stop() {
#if defined(ARDUINO_ARCH_ESP32) && BUZZER_USE_TONE
    stopEspChannel(0);
    stopEspChannel(1);
#elif BUZZER_USE_TONE && !(IR_HW_ENABLED && BUZZER_DISABLE_TONE_WHEN_IR)
    if (_loud != 255) noTone(_loud);
    if (_quiet != 255) noTone(_quiet);
#else
    _activeMask = 0;
    _activeUntilMs = 0;
#endif
    if (_loud != 255) digitalWrite(_loud, LOW);
    if (_quiet != 255) digitalWrite(_quiet, LOW);

#if IR_HW_ENABLED && BUZZER_USE_TONE && BUZZER_REINIT_IR_AFTER_TONE
    _irReinitAtMs = 0;
#endif
  }

private:
  bool _muted{false};
  bool _both{false};

  uint8_t selectPin(BuzzerOut out) const {
    return (out == BUZZER_OUT_LOUD) ? _loud : _quiet;
  }

#if defined(ARDUINO_ARCH_ESP32) && BUZZER_USE_TONE
  static constexpr bool isChannelActiveMode(int idx) {
    return (idx == 0) ? (BUZZER_LOUD_ACTIVE != 0) : (BUZZER_QUIET_ACTIVE != 0);
  }

  void initEsp32Ledc() {
    if (_ledcReady) return;
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
    if (_loud != 255 && !isChannelActiveMode(0)) ledcAttachChannel(_loud, 2000, 10, BUZZER_LEDC_CH_LOUD);
    if (_quiet != 255 && !isChannelActiveMode(1)) ledcAttachChannel(_quiet, 2000, 10, BUZZER_LEDC_CH_QUIET);
#else
    if (!isChannelActiveMode(0)) {
      ledcSetup(BUZZER_LEDC_CH_LOUD, 2000, 10);
      if (_loud != 255) ledcAttachPin(_loud, BUZZER_LEDC_CH_LOUD);
    }
    if (!isChannelActiveMode(1)) {
      ledcSetup(BUZZER_LEDC_CH_QUIET, 2000, 10);
      if (_quiet != 255) ledcAttachPin(_quiet, BUZZER_LEDC_CH_QUIET);
    }
#endif
    _ledcReady = true;
  }

  void playEspChannel(int idx, uint16_t freqHz, uint16_t ms) {
    if (!_ledcReady) initEsp32Ledc();
    uint8_t pin = (idx == 0) ? _loud : _quiet;
    if (pin == 255) return;
    if (isChannelActiveMode(idx)) {
      digitalWrite(pin, HIGH);
    } else {
      uint16_t f = (uint16_t)constrain((int)freqHz, 100, 8000);
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
      ledcWriteTone(pin, (uint32_t)f);
#else
      uint8_t ch = (idx == 0) ? BUZZER_LEDC_CH_LOUD : BUZZER_LEDC_CH_QUIET;
      ledcWriteTone(ch, f);
#endif
    }
    _chanActive[idx] = true;
    _chanUntilMs[idx] = (ms == 0) ? 0xFFFFFFFFUL : (millis() + (unsigned long)ms);
  }

  void stopEspChannel(int idx) {
    uint8_t pin = (idx == 0) ? _loud : _quiet;
    _chanActive[idx] = false;
    _chanUntilMs[idx] = 0;
    if (pin == 255) return;
    if (isChannelActiveMode(idx)) {
      digitalWrite(pin, LOW);
      return;
    }
    if (!_ledcReady) return;
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcWriteTone(pin, 0);
    ledcWrite(pin, 0);
#else
    uint8_t ch = (idx == 0) ? BUZZER_LEDC_CH_LOUD : BUZZER_LEDC_CH_QUIET;
    ledcWriteTone(ch, 0);
    ledcWrite(ch, 0);
#endif
  }

  bool _ledcReady{false};
  bool _chanActive[2]{false, false};
  unsigned long _chanUntilMs[2]{0, 0};
#endif

  uint8_t _loud{255};
  uint8_t _quiet{255};

#if !defined(ARDUINO_ARCH_ESP32) && !(BUZZER_USE_TONE && !(IR_HW_ENABLED && BUZZER_DISABLE_TONE_WHEN_IR))
  uint8_t _activeMask{0};
  unsigned long _activeUntilMs{0};
#endif

#if IR_HW_ENABLED && BUZZER_USE_TONE && BUZZER_REINIT_IR_AFTER_TONE
  unsigned long _irReinitAtMs{0};
#endif
};

struct BuzzerNote {
  uint16_t freq;
  uint16_t durMs;
  uint16_t gapMs;
};

class BuzzerSongPlayer {
public:
  void begin(BuzzerPair *pair) {
    _pair = pair;
    stop();
  }

  void setDefaultOut(BuzzerOut out) { _defaultOut = out; }
  BuzzerOut defaultOut() const { return _defaultOut; }

  void play(const String &name, BuzzerOut out) {
    const BuzzerNote *song = nullptr;
    uint8_t len = 0;
    if (!resolveSong(name, song, len)) return;

    _song = song;
    _len = len;
    _idx = 0;
    _out = out;
    _state = PLAYING;
    _nextMs = 0;
  }

  void playDefault(const String &name) { play(name, _defaultOut); }

  void stop() {
    _state = IDLE;
    _song = nullptr;
    _len = 0;
    _idx = 0;
    _nextMs = 0;
  }

  bool isPlaying() const { return _state != IDLE && _song != nullptr && _len > 0; }

  void update() {
    if (_state == IDLE || !_pair || !_song || _len == 0) return;

    unsigned long now = millis();
    if (_nextMs != 0 && (long)(now - _nextMs) < 0) return;

    if (_idx >= _len) {
      stop();
      return;
    }

    BuzzerNote n;
#if defined(ARDUINO_ARCH_AVR)
    n.freq = pgm_read_word(&_song[_idx].freq);
    n.durMs = pgm_read_word(&_song[_idx].durMs);
    n.gapMs = pgm_read_word(&_song[_idx].gapMs);
#else
    n = _song[_idx];
#endif

    if (n.freq > 0 && n.durMs > 0) {
      _pair->beepOn(_out, n.freq, n.durMs);
      _nextMs = now + (unsigned long)n.durMs + (unsigned long)n.gapMs;
    } else {
      _nextMs = now + (unsigned long)n.gapMs;
    }
    _idx++;
  }

private:
  enum State : uint8_t { IDLE = 0, PLAYING = 1 };

  static bool resolveSong(const String &name, const BuzzerNote *&outSong, uint8_t &outLen);

  static const BuzzerNote SONG_WALLE[];
  static const BuzzerNote SONG_BB8[];
  static const BuzzerNote SONG_BB8_1[];
  static const BuzzerNote SONG_BB8_2[];
  static const BuzzerNote SONG_BB8_3[];

  BuzzerPair *_pair{nullptr};
  const BuzzerNote *_song{nullptr};
  uint8_t _len{0};
  uint8_t _idx{0};
  unsigned long _nextMs{0};
  BuzzerOut _defaultOut{BUZZER_OUT_LOUD};
  BuzzerOut _out{BUZZER_OUT_QUIET};
  State _state{IDLE};
};

inline const BuzzerNote BuzzerSongPlayer::SONG_WALLE[] = {
  {880, 80, 30}, {0, 0, 40}, {1319, 120, 50}, {988, 90, 80}, {1175, 140, 60},
  {0, 0, 70}, {784, 120, 40}, {988, 160, 100},
};

inline const BuzzerNote BuzzerSongPlayer::SONG_BB8[] = {
  {1100, 50, 20}, {1245, 50, 20}, {1320, 60, 30}, {0, 0, 40},
  {980, 80, 30}, {1320, 60, 40}, {0, 0, 60}, {1200, 80, 120},
};

inline const BuzzerNote BuzzerSongPlayer::SONG_BB8_1[] = {
  {1200, 40, 10}, {1400, 40, 10}, {1600, 40, 10}, {0, 0, 50},
  {1150, 60, 10}, {1300, 60, 10},
};

inline const BuzzerNote BuzzerSongPlayer::SONG_BB8_2[] = {
  {880, 60, 10}, {0, 0, 20}, {1500, 40, 0}, {1100, 50, 20},
  {1700, 40, 0}, {1200, 60, 0},
};

inline const BuzzerNote BuzzerSongPlayer::SONG_BB8_3[] = {
  {1500, 30, 5}, {1600, 30, 5}, {1700, 30, 5}, {1500, 100, 10},
  {1200, 40, 5}, {1300, 40, 5},
};

inline bool BuzzerSongPlayer::resolveSong(const String &name, const BuzzerNote *&outSong, uint8_t &outLen) {
  if (name.equalsIgnoreCase("walle") || name.equalsIgnoreCase("wall-e")) {
    outSong = SONG_WALLE;
    outLen = (uint8_t)(sizeof(SONG_WALLE) / sizeof(SONG_WALLE[0]));
    return true;
  }
  if (name.equalsIgnoreCase("bb8") || name.equalsIgnoreCase("bb-8")) {
    outSong = SONG_BB8;
    outLen = (uint8_t)(sizeof(SONG_BB8) / sizeof(SONG_BB8[0]));
    return true;
  }
  if (name.indexOf("bb8_1") >= 0) { outSong = SONG_BB8_1; outLen = sizeof(SONG_BB8_1) / sizeof(BuzzerNote); return true; }
  if (name.indexOf("bb8_2") >= 0) { outSong = SONG_BB8_2; outLen = sizeof(SONG_BB8_2) / sizeof(BuzzerNote); return true; }
  if (name.indexOf("bb8_3") >= 0) { outSong = SONG_BB8_3; outLen = sizeof(SONG_BB8_3) / sizeof(BuzzerNote); return true; }
  return false;
}

#endif // BUZZER_ENABLED

#endif // SENTRY_PERIPHERALS_BUZZER_H
