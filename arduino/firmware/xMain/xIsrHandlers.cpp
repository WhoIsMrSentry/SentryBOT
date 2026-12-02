#include "peripherals/xHallEncoder.h"
#include "peripherals/xUltrasonic.h"

#if defined(ARDUINO_ARCH_ESP32)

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
