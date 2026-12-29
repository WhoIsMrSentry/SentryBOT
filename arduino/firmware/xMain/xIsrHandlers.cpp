#include "peripherals/xHallEncoder.h"
#include "peripherals/xUltrasonic.h"
#include "actuators/xStepGen.h"

StepChannel g_stepCh[2];

#if defined(ARDUINO_ARCH_ESP32)
#include "soc/soc.h"
#include "soc/gpio_reg.h"

static inline void IRAM_ATTR stepPinWrite(uint8_t pin, bool high) {
  if (pin < 32) REG_WRITE(high ? GPIO_OUT_W1TS_REG : GPIO_OUT_W1TC_REG, 1UL << pin);
  else REG_WRITE(high ? GPIO_OUT1_W1TS_REG : GPIO_OUT1_W1TC_REG, 1UL << (pin - 32));
}

// One tick per channel: finish a pulse, apply a pending DIR change (one tick of setup time before
// the next STEP edge), honour the exact stop target, then advance the Q16 phase accumulator.
static inline void IRAM_ATTR stepTick(StepChannel &c) {
  if (c.pulseHigh) {
    stepPinWrite(c.stepPin, false);
    c.pulseHigh = false;
    return;
  }
  uint32_t r = c.rate;
  if (r == 0) return;
  int8_t d = c.dir;
  if (d != c.dirApplied) {
    stepPinWrite(c.dirPin, d > 0);
    c.dirApplied = d;
    return;
  }
  if (c.hasTarget && c.pos == c.target) {
    c.rate = 0;
    return;
  }
  c.phase += r;
  if (c.phase < 0x10000UL) return;
  c.phase -= 0x10000UL;
  stepPinWrite(c.stepPin, true);
  c.pulseHigh = true;
  c.pos = c.pos + d;
}

void IRAM_ATTR stepGenIsr() {
  stepTick(g_stepCh[0]);
  stepTick(g_stepCh[1]);
}

// Defined out-of-line in a non-header translation unit so Xtensa GCC emits
// standard .iram1 + .iram1.literal sections instead of COMDAT linkonce sections
// that trigger "dangerous relocation: l32r: literal placed after use".
void IRAM_ATTR HallEncoder::pulseIsr(void *arg) {
  HallEncoder *self = static_cast<HallEncoder *>(arg);
  if (!self) return;
  unsigned long nowUs = micros();
  if ((unsigned long)(nowUs - self->_lastDebounceUs) >= self->_debounceUs) {
    self->_lastDebounceUs = nowUs;
    self->_count = self->_count + 1;
    self->_periodUs = nowUs - self->_lastPulseUs;
    self->_lastPulseUs = nowUs;
  }
}

void IRAM_ATTR Ultrasonic::echoIsr(void *arg) {
  Ultrasonic *self = static_cast<Ultrasonic *>(arg);
  if (!self) return;
  unsigned long nowUs = micros();
  if (digitalRead(self->_echo) == HIGH) {
    self->_echoRiseUs = nowUs;
  } else if (self->_echoRiseUs != 0) {
    self->_echoDurUs = nowUs - self->_echoRiseUs;
    self->_echoRiseUs = 0;
    self->_echoDone = true;
  }
}

#endif // ARDUINO_ARCH_ESP32
