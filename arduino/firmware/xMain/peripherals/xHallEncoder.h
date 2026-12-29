#ifndef SENTRY_PERIPHERALS_HALL_ENCODER_H
#define SENTRY_PERIPHERALS_HALL_ENCODER_H

#include <Arduino.h>
#include <stdlib.h>
#include "../xConfig.h"
#if defined(ARDUINO_ARCH_ESP32)
#include <esp_timer.h>
#endif

// Wheel Hall encoder on ESP32-S3 GPIO 4/5 (ADC1), selected per board jumper JP_H0/JP_H1:
//  - Analog (1-2 = AO, default, HALL_ANALOG_MODE 1): KY-024 / 49E linear output (idle ~1.65 V,
//    1k/47nF RC). One esp_timer samples every analog encoder at HALL_SAMPLE_HZ; each sensor has a
//    boot-time median baseline (slowly tracked while no magnet is present) and two hysteresis
//    thresholds, so a magnet of either polarity counts exactly once per pass.
//  - Digital (2-3 = DO, LM393 open collector + module pull-up): RISING-edge interrupt with a
//    software debounce of HALL_DEBOUNCE_MS.
// Counts have a single writer (sampler task or ISR); reset() only moves a base offset, so the
// control task on the other core never races the counter.
class HallEncoder {
public:
  HallEncoder() = default;

  void begin(uint8_t pin, uint16_t pulsesPerRev = HALL_PULSES_PER_REV, bool analog = HALL_ANALOG_MODE) {
    _pin = pin;
    _ppr = pulsesPerRev > 0 ? pulsesPerRev : 1;
    _analog = analog;
    _count = 0;
    _base = 0;
    _lastDebounceUs = 0;
    if (_analog) beginAnalog();
    else beginDigital();
  }

  // Loop hook: only needed for the polled fallback on non-ESP32 targets.
  void update() {
#if !defined(ARDUINO_ARCH_ESP32)
    if (_analog) processSample(analogRead(_pin));
    else pollDigital();
#endif
  }

  void reset() { _base = _count; }
  unsigned long getCount() const { return (unsigned long)(_count - _base); }

  void setPulsesPerRev(uint16_t ppr) { _ppr = (ppr > 0) ? ppr : 1; }
  uint16_t getPulsesPerRev() const { return _ppr; }
  float getRevolutions() const { return (float)getCount() / (float)_ppr; }

  void setDebounceMs(unsigned long ms) { _debounceUs = ms * 1000UL; }

  // Pulse rate from the period between the last two pulses; decays once pulses stop arriving and
  // reads 0 after HALL_RATE_TIMEOUT_MS. Far better than counting 0..1 pulses per PID interval.
  float pulseRateHz() const {
    unsigned long last = _lastPulseUs, period = _periodUs;
    if (period == 0 || last == 0) return 0.0f;
    unsigned long since = micros() - last;
    if (since > (unsigned long)HALL_RATE_TIMEOUT_MS * 1000UL) return 0.0f;
    return 1000000.0f / (float)max(period, since);
  }

  bool isAnalog() const { return _analog; }
  int baseline() const { return (int)(_baseQ8 >> 8); }

private:
#if defined(ARDUINO_ARCH_ESP32)
  // Out-of-line in xIsrHandlers.cpp to avoid Xtensa COMDAT .iram1 literal relocation
  static void IRAM_ATTR pulseIsr(void *arg);
#endif

  // ---------- digital (DO) ----------
  void beginDigital() {
    pinMode(_pin, INPUT_PULLUP); // harmless next to the module's own pull-up
#if defined(ARDUINO_ARCH_ESP32)
    if (!_isrAttached) {
      attachInterruptArg(digitalPinToInterrupt(_pin), pulseIsr, this, RISING);
      _isrAttached = true;
    }
#else
    _lastLevel = digitalRead(_pin);
#endif
  }

#if !defined(ARDUINO_ARCH_ESP32)
  void pollDigital() {
    int s = digitalRead(_pin);
    unsigned long nowUs = micros();
    if (s == HIGH && _lastLevel == LOW && (unsigned long)(nowUs - _lastDebounceUs) >= _debounceUs) {
      _lastDebounceUs = nowUs;
      _count = _count + 1;
    }
    _lastLevel = s;
  }
#endif

  // ---------- analog (AO) ----------
  void beginAnalog() {
    pinMode(_pin, INPUT);
    int median = sampleMedian();
    bool ok = abs(median - HALL_BASELINE_NOMINAL) <= HALL_BASELINE_MAX_DEV;
    _baseQ8 = (int32_t)(ok ? median : HALL_BASELINE_NOMINAL) << 8;
    _active = false;
    _confirm = 0;
    SERIAL_IO.print(F("{\"info\":\"hall_baseline\",\"pin\":"));
    SERIAL_IO.print((int)_pin);
    SERIAL_IO.print(F(",\"median\":"));
    SERIAL_IO.print(median);
    SERIAL_IO.print(F(",\"baseline\":"));
    SERIAL_IO.print(baseline());
    SERIAL_IO.print(F(",\"ok\":"));
    SERIAL_IO.print(ok ? F("true") : F("false")); // false: magnet in front at boot or sensor missing
    SERIAL_IO.println('}');
    registerAnalog(this);
  }

  int sampleMedian() const {
    int s[HALL_BASELINE_SAMPLES];
    for (int i = 0; i < HALL_BASELINE_SAMPLES; ++i) {
      int v = analogRead(_pin);
      int j = i;
      while (j > 0 && s[j - 1] > v) { s[j] = s[j - 1]; --j; } // insertion sort
      s[j] = v;
      delayMicroseconds(500);
    }
    return s[HALL_BASELINE_SAMPLES / 2];
  }

  static int deviation(int v, int base) {
    int d = v - base;
    if (HALL_ANALOG_POLARITY > 0) return d;   // only above baseline
    if (HALL_ANALOG_POLARITY < 0) return -d;  // only below baseline
    return abs(d);                            // either pole
  }

  // Two-threshold hysteresis, HALL_ANALOG_CONFIRM consecutive samples per transition.
  void processSample(int v) {
    int base = baseline();
    int dev = deviation(v, base);
    if (!_active) {
      if (dev >= HALL_ANALOG_TRIGGER) {
        if (++_confirm >= HALL_ANALOG_CONFIRM) {
          _active = true;
          _confirm = 0;
          unsigned long nowUs = micros();
          _count = _count + 1;
          _periodUs = nowUs - _lastPulseUs;
          _lastPulseUs = nowUs;
        }
        return;
      }
      _confirm = 0;
      if (abs(v - base) <= HALL_ANALOG_RELEASE) _baseQ8 += (((int32_t)v << 8) - _baseQ8) >> HALL_BASELINE_TRACK_SHIFT;
      return;
    }
    if (dev <= HALL_ANALOG_RELEASE) {
      if (++_confirm >= HALL_ANALOG_CONFIRM) {
        _active = false;
        _confirm = 0;
      }
    } else {
      _confirm = 0;
    }
  }

  static void registerAnalog(HallEncoder *enc) {
    if (s_analogCount >= 2) return;
    s_analog[s_analogCount++] = enc;
#if defined(ARDUINO_ARCH_ESP32)
    if (s_timer) return;
    esp_timer_create_args_t args = {};
    args.callback = &HallEncoder::sampleAll;
    args.dispatch_method = ESP_TIMER_TASK;
    args.name = "hall_adc";
    args.skip_unhandled_events = true;
    if (esp_timer_create(&args, &s_timer) == ESP_OK) {
      esp_timer_start_periodic(s_timer, 1000000ULL / HALL_SAMPLE_HZ);
    }
#endif
  }

  static void sampleAll(void *) {
    for (uint8_t i = 0; i < s_analogCount; ++i) {
      HallEncoder *e = s_analog[i];
      e->processSample(analogRead(e->_pin));
    }
  }

  static inline HallEncoder *s_analog[2] = {nullptr, nullptr};
  static inline uint8_t s_analogCount = 0;
#if defined(ARDUINO_ARCH_ESP32)
  static inline esp_timer_handle_t s_timer = nullptr;
#endif

  uint8_t _pin{255};
  uint16_t _ppr{4};
  bool _analog{false};
  bool _isrAttached{false};
  volatile unsigned long _count{0};
  volatile unsigned long _base{0};
  volatile unsigned long _lastDebounceUs{0};
  volatile unsigned long _debounceUs{(unsigned long)HALL_DEBOUNCE_MS * 1000UL};
  volatile unsigned long _lastPulseUs{0};
  volatile unsigned long _periodUs{0};
  // analog state (owned by the sampler task after begin)
  int32_t _baseQ8{(int32_t)HALL_BASELINE_NOMINAL << 8};
  bool _active{false};
  uint8_t _confirm{0};
#if !defined(ARDUINO_ARCH_ESP32)
  int _lastLevel{LOW};
#endif
};

#endif // SENTRY_PERIPHERALS_HALL_ENCODER_H
