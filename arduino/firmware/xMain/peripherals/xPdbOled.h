// 0.96" SSD1306 on the power board. Frames are drawn into the Adafruit GFX buffer, then only
// the changed PDB_OLED_CHUNK_BYTES slices are pushed, one per call, so the shared I2C bus is
// never held long enough to starve the polled steppers (a full 1 KB push takes ~100 ms).
#ifndef SENTRY_PERIPHERALS_PDB_OLED_H
#define SENTRY_PERIPHERALS_PDB_OLED_H

#include <Arduino.h>
#include <Wire.h>
#include <string.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include "../xConfig.h"
#include "../xProtocol.h"

class PdbOled {
public:
  static constexpr uint8_t W = 128;
  static constexpr uint8_t H = 64;
  static constexpr uint16_t BUF_BYTES = (uint16_t)W * H / 8;
  static constexpr uint16_t CHUNKS = BUF_BYTES / PDB_OLED_CHUNK_BYTES;
  static_assert(W % PDB_OLED_CHUNK_BYTES == 0, "PDB_OLED_CHUNK_BYTES must divide the 128-px row");

  bool begin(uint8_t addr) {
    _addr = addr;
    _ok = Protocol::i2cProbe(addr) && _d.begin(SSD1306_SWITCHCAPVCC, addr, false, false);
    if (!_ok) return false;
    _d.cp437(true); // CP437 glyphs: 0x94 = o-umlaut, 0x81 = u-umlaut
    _d.setTextWrap(false);
    _d.setTextColor(SSD1306_WHITE, SSD1306_BLACK);
    _d.clearDisplay();
    _d.display(); // one blocking full push at boot, then incremental
    memset(_sent, 0, sizeof(_sent));
    return true;
  }

  bool ok() const { return _ok; }
  Adafruit_SSD1306 &gfx() { return _d; }

  // Panel off (low-power state); the next begin() turns it back on.
  void sleep() {
    if (!_ok) return;
    _d.ssd1306_command(SSD1306_DISPLAYOFF);
    _pending = false;
  }

  void beginFrame() { _d.clearDisplay(); }
  void endFrame() { _pending = true; }

  void text(int16_t x, int16_t y, uint8_t size, const char *s) {
    _d.setTextSize(size);
    _d.setCursor(x, y);
    _d.print(s);
  }

  // Horizontal bar: outline plus a fill proportional to pct (0..100).
  void bar(int16_t y, int16_t h, float pct) {
    _d.drawRect(0, y, W, h, SSD1306_WHITE);
    int16_t fill = (int16_t)constrain((int)((W - 4) * pct / 100.0f), 0, W - 4);
    if (fill > 0) _d.fillRect(2, y + 2, fill, h - 4, SSD1306_WHITE);
  }

  // Push at most one changed chunk, at most every gapMs.
  void service(unsigned long now, unsigned long gapMs) {
    if (!_ok || !_pending || (unsigned long)(now - _lastChunkMs) < gapMs) return;
    const uint8_t *buf = _d.getBuffer();
    for (uint16_t n = 0; n < CHUNKS; ++n) {
      uint16_t off = _cursor * PDB_OLED_CHUNK_BYTES;
      _cursor = (uint16_t)((_cursor + 1) % CHUNKS);
      if (memcmp(buf + off, _sent + off, PDB_OLED_CHUNK_BYTES) == 0) continue;
      if (sendChunk(off, buf + off)) memcpy(_sent + off, buf + off, PDB_OLED_CHUNK_BYTES);
      _lastChunkMs = now;
      return;
    }
    _pending = false; // full scan found nothing new
  }

private:
  bool sendChunk(uint16_t off, const uint8_t *data) {
    uint8_t page = (uint8_t)(off / W);
    uint8_t col = (uint8_t)(off % W);
    Wire.beginTransmission(_addr);
    Wire.write((uint8_t)0x00);                      // command stream
    Wire.write((uint8_t)0x21);                      // column range
    Wire.write(col);
    Wire.write((uint8_t)(col + PDB_OLED_CHUNK_BYTES - 1));
    Wire.write((uint8_t)0x22);                      // page range
    Wire.write(page);
    Wire.write(page);
    uint8_t st = Wire.endTransmission();
    Protocol::recordWireStatus(st);
    if (st != 0) return false;
    Wire.beginTransmission(_addr);
    Wire.write((uint8_t)0x40);                      // data stream
    Wire.write(data, PDB_OLED_CHUNK_BYTES);
    st = Wire.endTransmission();
    Protocol::recordWireStatus(st);
    return st == 0;
  }

  Adafruit_SSD1306 _d{W, H, &Wire, -1, I2C_FREQ_HZ, I2C_FREQ_HZ};
  uint8_t _sent[BUF_BYTES];
  uint8_t _addr{PDB_OLED_ADDR};
  uint16_t _cursor{0};
  unsigned long _lastChunkMs{0};
  bool _pending{false};
  bool _ok{false};
};

#endif // SENTRY_PERIPHERALS_PDB_OLED_H
