#ifndef SENTRY_PERIPHERALS_LCD_DISPLAY_H
#define SENTRY_PERIPHERALS_LCD_DISPLAY_H

#include <Arduino.h>
#include "../xConfig.h"
#include "../app/menu/xMenuDraw.h"

#if LCD_ENABLED
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// 20x4 HD44780 behind a PCF8574. Frames are stored and compared with what the panel shows; only
// changed cells are written, a few per control-loop pass (a full repaint is ~110 ms of I2C traffic).
class LcdDisplay {
public:
  void begin(uint8_t addr) {
    _addr = addr;
    _lcd = new LiquidCrystal_I2C(addr, LCD_W, LCD_H);
    _lcd->init();
    _lcd->backlight();
    _lcd->clear();
    forget();
  }

  void setBacklight(bool on) {
    if (!_lcd) return;
    if (on) _lcd->backlight();
    else _lcd->noBacklight();
  }

  // false = write a frame at once (boot), true = service() spreads it.
  void setAsync(bool on) { _async = on; }

  void show(const LcdFrame &f) {
    if (!_lcd) return;
    placeGlyphs(f);
    for (uint8_t r = 0; r < LCD_H; ++r) {
      for (uint8_t c = 0; c < LCD_W; ++c) _want[r][c] = cellFor((uint8_t)f.row[r][c]);
    }
    if (!_async) flushCells(255);
  }

  void service() {
    if (!_lcd || !_async) return;
    if (_slotDirty) loadOneGlyph(); // ~13 ms, so nothing else in this pass
    else flushCells(LCD_CHARS_PER_SERVICE);
  }

  // Motor noise can knock the 4-bit interface out of step (garbage on the panel). Same start
  // sequence as after power-up, but without the long delays; then everything is written again.
  void resync() {
    if (!_lcd) return;
    for (uint8_t i = 0; i < 3; ++i) { nibble(0x30); delayMicroseconds(4500); }
    nibble(0x20);
    _lcd->command(0x28); // 4 bit, 2 logical lines, 5x8
    _lcd->command(0x0C); // display on, no cursor
    _lcd->command(0x06); // left to right
    forget();
  }

private:
  static constexpr uint8_t SLOTS = 8; // CGRAM
  static constexpr uint8_t NO_GLYPH = 0xFF;

  void forget() {
    memset(_shown, 0xFE, sizeof(_shown)); // 0xFE is never used: every cell counts as changed
    _slotDirty = 0;
    for (uint8_t s = 0; s < SLOTS; ++s) if (_slot[s] != NO_GLYPH) _slotDirty |= 1u << s;
  }

  static bool isGlyph(uint8_t ch) { return ch >= LCD_GLYPH_FIRST && ch < LCD_GLYPH_FIRST + LCD_GLYPH_COUNT; }

  int8_t slotOf(uint8_t glyph) const {
    for (uint8_t s = 0; s < SLOTS; ++s) if (_slot[s] == glyph) return (int8_t)s;
    return -1;
  }

  uint8_t cellFor(uint8_t ch) const {
    if (!isGlyph(ch)) return ch;
    int8_t s = slotOf(ch - LCD_GLYPH_FIRST);
    return s >= 0 ? (uint8_t)s : ' ';
  }

  // Glyphs that stay on screen keep their slot; new ones take the slots this frame does not need.
  void placeGlyphs(const LcdFrame &f) {
    uint8_t need[SLOTS], n = 0, keep = 0;
    for (uint8_t r = 0; r < LCD_H; ++r) {
      for (uint8_t c = 0; c < LCD_W; ++c) {
        const uint8_t ch = (uint8_t)f.row[r][c];
        if (!isGlyph(ch)) continue;
        const uint8_t g = ch - LCD_GLYPH_FIRST;
        const int8_t s = slotOf(g);
        if (s >= 0) { keep |= 1u << s; continue; }
        bool listed = false;
        for (uint8_t i = 0; i < n; ++i) listed |= (need[i] == g);
        if (!listed && n < SLOTS) need[n++] = g;
      }
    }
    for (uint8_t s = 0, i = 0; s < SLOTS && i < n; ++s) {
      if (keep & (1u << s)) continue;
      _slot[s] = need[i++];
      _slotDirty |= 1u << s;
    }
  }

  void loadOneGlyph() {
    for (uint8_t s = 0; s < SLOTS; ++s) {
      if (!(_slotDirty & (1u << s))) continue;
      uint8_t bits[8];
      memcpy(bits, LCD_GLYPHS[_slot[s]], sizeof(bits));
      _lcd->createChar(s, bits);
      _slotDirty &= (uint8_t)~(1u << s);
      return;
    }
  }

  void flushCells(uint8_t budget) {
    while (!_async && _slotDirty) loadOneGlyph();
    int8_t curR = -1, curC = -1;
    for (uint8_t r = 0; r < LCD_H && budget; ++r) {
      for (uint8_t c = 0; c < LCD_W && budget; ++c) {
        if (_want[r][c] == _shown[r][c]) continue;
        if (r != curR || c != curC) _lcd->setCursor(c, r);
        _lcd->write(_want[r][c]);
        _shown[r][c] = _want[r][c];
        curR = (int8_t)r;
        curC = (int8_t)(c + 1);
        budget--;
      }
    }
  }

  // Backpack wiring: P0 RS, P1 RW, P2 EN, P3 backlight, P4..P7 data.
  void nibble(uint8_t high) {
    const uint8_t base = high | 0x08;
    Wire.beginTransmission(_addr);
    Wire.write((uint8_t)(base | 0x04));
    Wire.write(base);
    Wire.endTransmission();
  }

  uint8_t _want[LCD_H][LCD_W] = {};
  uint8_t _shown[LCD_H][LCD_W] = {};
  uint8_t _slot[SLOTS] = {NO_GLYPH, NO_GLYPH, NO_GLYPH, NO_GLYPH, NO_GLYPH, NO_GLYPH, NO_GLYPH, NO_GLYPH};
  uint8_t _slotDirty{0};
  bool _async{false};
  LiquidCrystal_I2C *_lcd{nullptr};
  uint8_t _addr{LCD_I2C_ADDR};
};
#endif

#endif // SENTRY_PERIPHERALS_LCD_DISPLAY_H
