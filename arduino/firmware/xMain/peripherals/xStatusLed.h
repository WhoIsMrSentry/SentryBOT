#ifndef SENTRY_PERIPHERALS_STATUS_LED_H
#define SENTRY_PERIPHERALS_STATUS_LED_H

#include <Arduino.h>
#include <math.h>
#include "../xConfig.h"
#if STATUS_NEOPIXEL_ENABLED
#include <Adafruit_NeoPixel.h>
#endif

// Onboard ESP32-S3-N16R8 Addressable NeoPixel (WS2812B on GPIO 48 by default)
// Provides instant visual hardware diagnostics for every operational & safety state.
// Driven via Adafruit_NeoPixel (NEO_GRB + NEO_KHZ800) with single-init RMT stability.

enum RobotLedState : uint8_t {
  LED_BOOTING = 0,      // Soft icy-white/blue breathe
  LED_WIFI_CONNECTING,  // Blue fast pulse (trying STA / starting AP)
  LED_STANDBY,          // Warm dim amber breathe (disarmed / waiting RE-ARM)
  LED_READY_IDLE,       // Calm cyan slow breathe (armed & link OK)
  LED_HEAD_TRACK,       // Mint-teal glow (head tracking / liveliness / active servo)
  LED_SKATE_DRIVE,      // Vivid emerald green pulse (skate driving)
  LED_CALIBRATING,      // Cyan-purple fast pulse (Hall / IMU calibration)
  LED_OBSTACLE_AVOID,   // Yellow rapid blink (Ultrasonic proximity < 25 cm)
  LED_STALL_FAULT,      // Amber / magenta alternating flash (Stepper/Hall stall)
  LED_ESTOP_HB_TIMEOUT, // Red double-blink + pause (Heartbeat link lost)
  LED_ESTOP_MANUAL,     // Solid/pulsing bright red (Latched E-STOP)
  LED_OVERHEAT_ALERT,   // Fast red-orange strobe (DS18B20 >= 60C)
  LED_TEST_RAINBOW,     // 3s rainbow sweep for user locate / RGB verification
};

class OnboardStatusLed {
public:
  void begin(uint8_t pin = STATUS_NEOPIXEL_PIN, uint8_t brightness = STATUS_NEOPIXEL_BRIGHTNESS) {
    _pin = pin;
    _brightness = brightness;
#if STATUS_NEOPIXEL_ENABLED
    if (_pixel) {
      delete _pixel;
      _pixel = nullptr;
    }
    neoPixelType order = STATUS_NEOPIXEL_SWAP_RG ? (NEO_RGB + NEO_KHZ800) : (NEO_GRB + NEO_KHZ800);
    _pixel = new Adafruit_NeoPixel(STATUS_NEOPIXEL_COUNT, _pin, order);
    _pixel->begin();
    _pixel->setBrightness(255); // software scale in writeHardwareRgb keeps fade lossless
    _pixel->clear();
    _pixel->show();
#endif
    setState(LED_BOOTING);
    renderImmediate();
  }

  void setBrightness(uint8_t b) {
    _brightness = b;
    _forceRender = true;
  }

  uint8_t brightness() const { return _brightness; }
  uint8_t pin() const { return _pin; }

  void setState(RobotLedState st) {
    if (_state != st) {
      _state = st;
      _forceRender = true;
    }
  }

  RobotLedState state() const { return _state; }

  void triggerTest(unsigned long durationMs = 3000UL) {
    _testUntilMs = millis() + durationMs;
    _forceRender = true;
  }

  bool isTestActive() const {
    return _testUntilMs != 0 && (long)(_testUntilMs - millis()) > 0;
  }

  // Evaluate priority-ordered robot state & render at ~33 Hz without blocking motion
  void update(
      bool overheat,
      bool estopped,
      bool hbTimedOut,
      bool stalled,
      bool obstacleActive,
      bool calibrating,
      bool wifiReady,
      bool linkAlive,
      bool drivingActive,
      bool headBusy
  ) {
#if !STATUS_NEOPIXEL_ENABLED
    (void)overheat; (void)estopped; (void)hbTimedOut; (void)stalled;
    (void)obstacleActive; (void)calibrating; (void)wifiReady;
    (void)linkAlive; (void)drivingActive; (void)headBusy;
    return;
#else
    if (isTestActive()) {
      _effectiveState = LED_TEST_RAINBOW;
    } else if (overheat) {
      _effectiveState = LED_OVERHEAT_ALERT;
    } else if (estopped && hbTimedOut) {
      _effectiveState = LED_ESTOP_HB_TIMEOUT;
    } else if (estopped) {
      _effectiveState = LED_ESTOP_MANUAL;
    } else if (stalled) {
      _effectiveState = LED_STALL_FAULT;
    } else if (obstacleActive) {
      _effectiveState = LED_OBSTACLE_AVOID;
    } else if (calibrating) {
      _effectiveState = LED_CALIBRATING;
    } else if (!wifiReady) {
      _effectiveState = LED_WIFI_CONNECTING;
    } else if (drivingActive) {
      _effectiveState = LED_SKATE_DRIVE;
    } else if (headBusy) {
      _effectiveState = LED_HEAD_TRACK;
    } else if (linkAlive) {
      _effectiveState = LED_READY_IDLE;
    } else {
      _effectiveState = LED_STANDBY;
    }

    unsigned long now = millis();
    if (!_forceRender && (now - _lastRenderMs) < 30UL) return;
    _forceRender = false;
    _lastRenderMs = now;
    renderState(_effectiveState, now);
#endif
  }

  void renderImmediate() {
#if STATUS_NEOPIXEL_ENABLED
    renderState(_state, millis());
#endif
  }

  RobotLedState effectiveState() const { return _effectiveState; }

  const char* stateCode() const { return stateCodeFor(_effectiveState); }
  const char* stateLabel() const { return stateLabelFor(_effectiveState); }
  void currentHexColor(char *outBuf, size_t len) const {
    snprintf(outBuf, len, "#%02X%02X%02X", _lastRawR, _lastRawG, _lastRawB);
  }

  static const char* stateCodeFor(RobotLedState st) {
    switch (st) {
      case LED_BOOTING:          return "booting";
      case LED_WIFI_CONNECTING:  return "wifi_connecting";
      case LED_STANDBY:          return "standby";
      case LED_READY_IDLE:       return "ready";
      case LED_HEAD_TRACK:       return "head_track";
      case LED_SKATE_DRIVE:      return "skate_drive";
      case LED_CALIBRATING:      return "calibrating";
      case LED_OBSTACLE_AVOID:   return "obstacle_avoid";
      case LED_STALL_FAULT:      return "stall_fault";
      case LED_ESTOP_HB_TIMEOUT: return "estop_hb_timeout";
      case LED_ESTOP_MANUAL:     return "estop";
      case LED_OVERHEAT_ALERT:   return "overheat";
      case LED_TEST_RAINBOW:     return "led_test";
      default:                   return "unknown";
    }
  }

  static const char* stateLabelFor(RobotLedState st) {
    switch (st) {
      case LED_BOOTING:          return "Boot / Init (White-Blue)";
      case LED_WIFI_CONNECTING:  return "Wi-Fi Connecting (Blue Pulse)";
      case LED_STANDBY:          return "Standby / Disarmed (Amber Dim)";
      case LED_READY_IDLE:       return "Ready / Connected (Cyan Breathe)";
      case LED_HEAD_TRACK:       return "Head Active / Tracking (Teal)";
      case LED_SKATE_DRIVE:      return "Driving / Skate (Emerald)";
      case LED_CALIBRATING:      return "Calibrating (Cyan-Purple)";
      case LED_OBSTACLE_AVOID:   return "Obstacle Avoid (Yellow Blink)";
      case LED_STALL_FAULT:      return "Stepper Stall (Amber-Magenta)";
      case LED_ESTOP_HB_TIMEOUT: return "E-STOP: Link Timeout (Red 2x Blink)";
      case LED_ESTOP_MANUAL:     return "E-STOP Active (Red)";
      case LED_OVERHEAT_ALERT:   return "OVERHEAT >=60C (Red-Orange Strobe)";
      case LED_TEST_RAINBOW:     return "RGB Locate Test (Rainbow)";
      default:                   return "Unknown";
    }
  }

private:
  void renderState(RobotLedState st, unsigned long nowMs) {
    uint8_t r = 0, g = 0, b = 0;
    float breath = 0.5f + 0.5f * sinf((float)(nowMs % 2400UL) * (6.2831853f / 2400.0f));
    float fastBreath = 0.5f + 0.5f * sinf((float)(nowMs % 700UL) * (6.2831853f / 700.0f));

    switch (st) {
      case LED_BOOTING:
        r = (uint8_t)(160.0f * fastBreath);
        g = (uint8_t)(210.0f * fastBreath);
        b = 255;
        break;

      case LED_WIFI_CONNECTING: {
        bool on = ((nowMs / 250UL) % 2UL) == 0;
        r = 0; g = on ? 90 : 15; b = on ? 255 : 40;
        break;
      }

      case LED_STANDBY: {
        float scale = 0.25f + 0.45f * breath;
        r = (uint8_t)(255.0f * scale);
        g = (uint8_t)(140.0f * scale);
        b = 0;
        break;
      }

      case LED_READY_IDLE: {
        float scale = 0.30f + 0.70f * breath;
        r = 0;
        g = (uint8_t)(190.0f * scale);
        b = (uint8_t)(255.0f * scale);
        break;
      }

      case LED_HEAD_TRACK:
        r = 0;
        g = (uint8_t)(180.0f + 75.0f * fastBreath);
        b = (uint8_t)(140.0f + 60.0f * fastBreath);
        break;

      case LED_SKATE_DRIVE:
        r = 0;
        g = (uint8_t)(140.0f + 115.0f * fastBreath);
        b = (uint8_t)(60.0f * fastBreath);
        break;

      case LED_CALIBRATING: {
        float w = 0.5f + 0.5f * sinf((float)(nowMs % 600UL) * (6.2831853f / 600.0f));
        r = (uint8_t)(180.0f * w);
        g = (uint8_t)(240.0f * (1.0f - w));
        b = 255;
        break;
      }

      case LED_OBSTACLE_AVOID: {
        bool on = ((nowMs / 130UL) % 2UL) == 0;
        r = on ? 255 : 40;
        g = on ? 190 : 25;
        b = 0;
        break;
      }

      case LED_STALL_FAULT: {
        bool alt = ((nowMs / 160UL) % 2UL) == 0;
        if (alt) { r = 255; g = 110; b = 0; }
        else     { r = 220; g = 0;   b = 255; }
        break;
      }

      case LED_ESTOP_HB_TIMEOUT: {
        unsigned long ph = nowMs % 1000UL;
        bool pulse = (ph < 120UL) || (ph >= 240UL && ph < 360UL);
        r = pulse ? 255 : 20;
        g = 0;
        b = 0;
        break;
      }

      case LED_ESTOP_MANUAL:
        r = (uint8_t)(150.0f + 105.0f * breath);
        g = 0;
        b = 0;
        break;

      case LED_OVERHEAT_ALERT: {
        bool alt = ((nowMs / 110UL) % 2UL) == 0;
        r = 255;
        g = alt ? 0 : 95;
        b = 0;
        break;
      }

      case LED_TEST_RAINBOW: {
        uint8_t wheelPos = (uint8_t)((nowMs / 8UL) & 0xFF);
        wheelRgb(wheelPos, r, g, b);
        break;
      }
    }

    _lastRawR = r;
    _lastRawG = g;
    _lastRawB = b;
    writeHardwareRgb(r, g, b);
  }

  static void wheelRgb(uint8_t pos, uint8_t &r, uint8_t &g, uint8_t &b) {
    pos = 255 - pos;
    if (pos < 85) {
      r = 255 - pos * 3; g = 0; b = pos * 3;
    } else if (pos < 170) {
      pos -= 85;
      r = 0; g = pos * 3; b = 255 - pos * 3;
    } else {
      pos -= 170;
      r = pos * 3; g = 255 - pos * 3; b = 0;
    }
  }

  void writeHardwareRgb(uint8_t r, uint8_t g, uint8_t b) {
#if STATUS_NEOPIXEL_ENABLED
    uint8_t sr = (uint8_t)(((uint16_t)r * (uint16_t)_brightness) / 255U);
    uint8_t sg = (uint8_t)(((uint16_t)g * (uint16_t)_brightness) / 255U);
    uint8_t sb = (uint8_t)(((uint16_t)b * (uint16_t)_brightness) / 255U);
    if (sr == _writtenR && sg == _writtenG && sb == _writtenB) return;
    _writtenR = sr; _writtenG = sg; _writtenB = sb;
    if (_pixel) {
      uint32_t c = _pixel->Color(sr, sg, sb);
      for (uint16_t i = 0; i < STATUS_NEOPIXEL_COUNT; i++) {
        _pixel->setPixelColor(i, c);
      }
      _pixel->show();
    }
#else
    (void)r; (void)g; (void)b;
#endif
  }

#if STATUS_NEOPIXEL_ENABLED
  Adafruit_NeoPixel *_pixel{nullptr};
#endif
  uint8_t _pin{STATUS_NEOPIXEL_PIN};
  uint8_t _brightness{STATUS_NEOPIXEL_BRIGHTNESS};
  RobotLedState _state{LED_BOOTING};
  RobotLedState _effectiveState{LED_BOOTING};
  unsigned long _lastRenderMs{0};
  unsigned long _testUntilMs{0};
  bool _forceRender{true};
  uint8_t _lastRawR{0}, _lastRawG{0}, _lastRawB{0};
  uint8_t _writtenR{255}, _writtenG{255}, _writtenB{255};
};

extern OnboardStatusLed g_statusLed;

#endif // SENTRY_PERIPHERALS_STATUS_LED_H
