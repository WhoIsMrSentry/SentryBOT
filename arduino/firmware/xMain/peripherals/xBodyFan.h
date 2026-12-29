// Body fans (5 V 2-wire on 5V_BODY, low-side IRLZ44N on the PDB) driven by a low-frequency LEDC PWM.
#ifndef SENTRY_PERIPHERALS_BODY_FAN_H
#define SENTRY_PERIPHERALS_BODY_FAN_H

#include <Arduino.h>
#include <math.h>
#include "../xConfig.h"

class BodyFan {
public:
  void begin() {
#if FAN_ENABLED && defined(ARDUINO_ARCH_ESP32)
  #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
    _ready = ledcAttachChannel(FAN_PWM_PIN, FAN_PWM_FREQ_HZ, FAN_PWM_RES_BITS, FAN_LEDC_CH);
  #else
    ledcSetup(FAN_LEDC_CH, FAN_PWM_FREQ_HZ, FAN_PWM_RES_BITS);
    ledcAttachPin(FAN_PWM_PIN, FAN_LEDC_CH);
    _ready = true;
  #endif
    write(0);
#endif
  }

  void setAuto() { _auto = true; }
  void setManual(uint8_t pct) {
    _auto = false;
    _manualPct = (uint8_t)min(100, (int)pct);
  }
  bool isAuto() const { return _auto; }
  uint8_t duty() const { return _applied; }

  // powered = fan supply present (see FAN_ON_MOTOR_RAIL); bodyC / convC = hottest body and
  // XL4016 heat-sink DS18B20 (NAN = none). Auto duty is the higher of the two curves.
  void tick(unsigned long now, bool powered, float bodyC, float convC) {
    uint8_t target = powered ? (_auto ? autoDuty(bodyC, convC) : _manualPct) : 0;
    if (target > 0 && target < FAN_MIN_DUTY_PCT) target = FAN_MIN_DUTY_PCT;
    if (target > 0 && _applied == 0) _kickUntil = now + FAN_KICK_MS;
    bool kicking = target > 0 && (long)(_kickUntil - now) > 0;
    uint8_t out = kicking ? 100 : target;
    _applied = target;
    if (out != _written) write(out);
  }

private:
  static uint8_t autoDuty(float bodyC, float convC) {
    if (isnan(bodyC) && isnan(convC)) return FAN_NO_TEMP_DUTY_PCT;
    return max(curve(bodyC, FAN_TEMP_ON_C, FAN_TEMP_FULL_C), curve(convC, FAN_CONV_ON_C, FAN_CONV_FULL_C));
  }

  static uint8_t curve(float tempC, float onC, float fullC) {
    if (isnan(tempC) || tempC < onC) return 0;
    float k = fullC > onC ? (tempC - onC) / (fullC - onC) : 1.0f;
    return (uint8_t)constrain((int)lroundf(FAN_MIN_DUTY_PCT + k * (100 - FAN_MIN_DUTY_PCT)), FAN_MIN_DUTY_PCT, 100);
  }

  void write(uint8_t pct) {
    _written = pct;
#if FAN_ENABLED && defined(ARDUINO_ARCH_ESP32)
    if (!_ready) return;
    uint32_t maxDuty = (1UL << FAN_PWM_RES_BITS) - 1UL;
    uint32_t duty = (maxDuty * pct) / 100UL;
  #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcWrite(FAN_PWM_PIN, duty);
  #else
    ledcWrite(FAN_LEDC_CH, duty);
  #endif
#endif
  }

  bool _ready{false};
  bool _auto{true};
  uint8_t _manualPct{0};
  uint8_t _applied{0};
  uint8_t _written{255};
  unsigned long _kickUntil{0};
};

#endif // SENTRY_PERIPHERALS_BODY_FAN_H
