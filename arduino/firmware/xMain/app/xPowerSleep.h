// Minimum-draw state after the battery policy cut the Pi: ESP32 deep sleep with a periodic timer
// wake. On wake setup() only measures the input (quickResumeCheck) and goes straight back to sleep
// unless it rose PDB_SLEEP_RESUME_MARGIN_V above the cut. The PCF8574 keeps its latch (own 3.3 V
// regulator on the PDB) and the stepper ENABLE pad is held "disabled" through the sleep.
#ifndef SENTRY_APP_POWER_SLEEP_H
#define SENTRY_APP_POWER_SLEEP_H

#include <Arduino.h>
#include "../xConfig.h"
#if defined(ARDUINO_ARCH_ESP32)
#include <esp_sleep.h>
#include <esp_system.h>
#include <driver/gpio.h>
#endif

#if defined(ARDUINO_ARCH_ESP32)
RTC_NOINIT_ATTR static uint32_t s_pdbSleepTag;
RTC_NOINIT_ATTR static float s_pdbSleepResumeV;
#else
static uint32_t s_pdbSleepTag;
static float s_pdbSleepResumeV;
#endif

namespace PdbSleep {

static constexpr uint32_t MAGIC = 0x51EE9B0FUL;

static inline bool armed() {
#if defined(ARDUINO_ARCH_ESP32)
  return esp_reset_reason() == ESP_RST_DEEPSLEEP && s_pdbSleepTag == MAGIC;
#else
  return false;
#endif
}

static inline float resumeVoltage() { return s_pdbSleepResumeV; }
static inline void clear() { s_pdbSleepTag = 0; }

// Release the ENABLE pad hold kept through deep sleep (normal boot path).
static inline void releaseHolds() {
#if defined(ARDUINO_ARCH_ESP32) && defined(PIN_STEPPER_ENABLE) && PIN_STEPPER_ENABLE >= 0
  gpio_hold_dis((gpio_num_t)PIN_STEPPER_ENABLE);
  gpio_deep_sleep_hold_dis();
#endif
}

static inline void enter(float resumeV) {
  s_pdbSleepResumeV = resumeV;
  s_pdbSleepTag = MAGIC;
#if defined(ARDUINO_ARCH_ESP32)
  #if defined(PIN_STEPPER_ENABLE) && PIN_STEPPER_ENABLE >= 0
  pinMode(PIN_STEPPER_ENABLE, OUTPUT);
  digitalWrite(PIN_STEPPER_ENABLE, STEPPER_ENABLE_ACTIVE_LOW ? HIGH : LOW); // drivers off
  gpio_hold_en((gpio_num_t)PIN_STEPPER_ENABLE);
  gpio_deep_sleep_hold_en();
  #endif
  SERIAL_IO.println(F("{\"info\":\"pdb_deep_sleep\"}"));
  SERIAL_IO.flush();
  esp_sleep_enable_timer_wakeup((uint64_t)PDB_SLEEP_CHECK_S * 1000000ULL);
  esp_deep_sleep_start();
#else
  (void)resumeV;
#endif
}

} // namespace PdbSleep

#endif // SENTRY_APP_POWER_SLEEP_H
