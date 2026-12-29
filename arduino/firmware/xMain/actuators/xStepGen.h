// Hardware-timer step generator. STEP pulses come from a timer ISR (integer phase accumulator,
// direct GPIO register writes, in IRAM), so blocking work in the control loop (RFID, LCD, DS18B20)
// can no longer starve the steppers. Speed ramps, position targets, PID and homing stay in task
// context (StepperPair) and only hand the ISR a rate, a direction and an optional stop position.
//
// The timer is started from setup() on the Arduino loop core (1), the same core as the control
// task, so the short critical sections below also exclude the ISR.
#ifndef ROBOT_STEP_GEN_H
#define ROBOT_STEP_GEN_H

#include <Arduino.h>
#include <math.h>
#include "../xConfig.h"

struct StepChannel {
  volatile int32_t pos;        // steps, written by the ISR
  volatile uint32_t rate;      // Q16 steps per tick (<= 0x8000: a pulse needs a high and a low tick)
  volatile int8_t dir;         // +1 / -1 requested by the task
  volatile bool hasTarget;     // ISR stops exactly at target (position moves never overshoot)
  volatile int32_t target;
  uint32_t phase;
  int8_t dirApplied;
  bool pulseHigh;
  uint8_t stepPin;
  uint8_t dirPin;
};

extern StepChannel g_stepCh[2];
void stepGenIsr(); // xIsrHandlers.cpp (IRAM, non-header TU)

namespace StepGen {

static inline void begin() {
  const uint8_t steps[2] = {PIN_STEPPER1_STEP, PIN_STEPPER2_STEP};
  const uint8_t dirs[2] = {PIN_STEPPER1_DIR, PIN_STEPPER2_DIR};
  for (uint8_t i = 0; i < 2; ++i) {
    StepChannel &c = g_stepCh[i];
    c.pos = 0; c.rate = 0; c.dir = 1; c.hasTarget = false; c.target = 0;
    c.phase = 0; c.dirApplied = 0; c.pulseHigh = false;
    c.stepPin = steps[i]; c.dirPin = dirs[i];
    pinMode(c.stepPin, OUTPUT);
    pinMode(c.dirPin, OUTPUT);
    digitalWrite(c.stepPin, LOW);
  }
#if defined(ARDUINO_ARCH_ESP32)
  #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  hw_timer_t *t = timerBegin(1000000);
  timerAttachInterrupt(t, &stepGenIsr);
  timerAlarm(t, 1000000UL / STEPGEN_TICK_HZ, true, 0);
  #else
  hw_timer_t *t = timerBegin(0, 80, true);
  timerAttachInterrupt(t, &stepGenIsr, true);
  timerAlarmWrite(t, 1000000UL / STEPGEN_TICK_HZ, true);
  timerAlarmEnable(t);
  #endif
#endif
}

static inline uint32_t rateFor(float stepsPerSec) {
  float r = fabsf(stepsPerSec) * 65536.0f / (float)STEPGEN_TICK_HZ;
  return (uint32_t)min(r, 32768.0f);
}

// Run at a signed speed; hasTarget arms the exact stop position (position moves).
static inline void command(uint8_t ch, float stepsPerSec, bool hasTarget, int32_t target) {
  StepChannel &c = g_stepCh[ch];
  if (stepsPerSec > 0.0f) c.dir = 1;
  else if (stepsPerSec < 0.0f) c.dir = -1;
  c.target = target;
  c.hasTarget = hasTarget;
  c.rate = rateFor(stepsPerSec);
}

static inline void halt(uint8_t ch) { g_stepCh[ch].rate = 0; }
static inline int32_t position(uint8_t ch) { return g_stepCh[ch].pos; }

static inline void setPosition(uint8_t ch, int32_t p) {
  noInterrupts();
  g_stepCh[ch].pos = p;
  g_stepCh[ch].target = p;
  interrupts();
}

} // namespace StepGen

#endif // ROBOT_STEP_GEN_H
