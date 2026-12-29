// The LCD panel, the I2C presence probe and the boot progress screen.
#ifndef SENTRY_APP_LCD_HUB_H
#define SENTRY_APP_LCD_HUB_H

#include <Arduino.h>
#include "../xConfig.h"
#include "../xProtocol.h"
#include "../xPeripherals.h"
#include "menu/xMenuPages.h"

// Available even with LCD_ENABLED == 0 for the boot diagnostics.
static inline bool i2cDevicePresent(uint8_t addr) { return Protocol::i2cProbe(addr); }

static inline void bootInfo(const char *name, bool ok) {
  SERIAL_IO.print(F("{\"info\":\"boot_check\",\"name\":\""));
  SERIAL_IO.print(name);
  SERIAL_IO.print(F("\",\"ok\":"));
  SERIAL_IO.print(ok ? F("true") : F("false"));
  SERIAL_IO.println('}');
}

extern bool g_lcd1Ok; // xMain.ino
#if LCD_ENABLED
extern LcdDisplay g_lcd1;
#endif

static inline void lcdShow(const LcdFrame &f) {
#if LCD_ENABLED
  if (g_lcd1Ok) g_lcd1.show(f);
#else
  (void)f;
#endif
}

// Progress bar plus "Guc karti: TAMAM" and what comes next. A failure stays longer on the panel.
static inline void bootStep(uint8_t step, uint8_t steps, const char *name, bool ok, const char *next) {
  Draw::Buf line, after;
  snprintf(line, sizeof(line), "%s: %s", name, ok ? "TAMAM" : "YOK");
  snprintf(after, sizeof(after), *next ? "%s: ..." : "%s", next);
  LcdFrame f;
  Pages::boot(f, (float)step / steps, line, after);
  lcdShow(f);
#if LCD_ENABLED
  if (BOOT_STATUS_ENABLED && g_lcd1Ok) delay(ok ? BOOT_STATUS_OK_MS : BOOT_STATUS_FAIL_MS);
#endif
}

#endif // SENTRY_APP_LCD_HUB_H
