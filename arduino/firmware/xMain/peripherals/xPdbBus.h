// Power board (PDB) I2C chips: ADS1115 ADC and PCF8574P rail switch.
// Every transaction is a few bytes (<1 ms at 100 kHz) so the polled steppers keep stepping.
#ifndef SENTRY_PERIPHERALS_PDB_BUS_H
#define SENTRY_PERIPHERALS_PDB_BUS_H

#include <Arduino.h>
#include <Wire.h>
#include "../xConfig.h"
#include "../xProtocol.h"

class PdbAds1115 {
public:
  bool begin(uint8_t addr) {
    _addr = addr;
    _fails = 0;
    _ok = Protocol::i2cProbe(addr);
    return _ok;
  }

  bool ok() const { return _ok; }

  // Start one single-shot conversion on AINx vs GND (comparator off).
  bool start(uint8_t ch) {
    uint16_t cfg = 0x8000u                               // OS: start conversion
                 | (uint16_t)((0x04u | (ch & 0x03u)) << 12) // MUX: AINx single-ended
                 | (uint16_t)((PDB_ADS_PGA_BITS & 0x07u) << 9)
                 | 0x0100u                               // single-shot mode
                 | (uint16_t)((PDB_ADS_DR_BITS & 0x07u) << 5)
                 | 0x0003u;                              // comparator disabled
    Wire.beginTransmission(_addr);
    Wire.write((uint8_t)0x01);
    Wire.write((uint8_t)(cfg >> 8));
    Wire.write((uint8_t)(cfg & 0xFF));
    return note(Wire.endTransmission() == 0);
  }

  // Read the last conversion in millivolts at the ADC pin.
  bool readMv(float &mv) {
    Wire.beginTransmission(_addr);
    Wire.write((uint8_t)0x00);
    if (!note(Wire.endTransmission() == 0)) return false;
    if (Wire.requestFrom((int)_addr, 2) != 2) return note(false);
    uint8_t hi = (uint8_t)Wire.read();
    uint8_t lo = (uint8_t)Wire.read();
    int16_t raw = (int16_t)(((uint16_t)hi << 8) | lo);
    mv = (float)raw * PDB_ADS_FSR_MV / 32768.0f;
    return note(true);
  }

  // Blocking read for boot-time calibration only (~PDB_ADS_CONV_MS).
  bool readBlockingMv(uint8_t ch, float &mv) {
    if (!start(ch)) return false;
    delay(PDB_ADS_CONV_MS);
    return readMv(mv);
  }

private:
  bool note(bool success) {
    if (!success) Protocol::recordI2cError();
    _fails = success ? 0 : (uint8_t)min(255, _fails + 1);
    _ok = (_fails < 8);
    return success;
  }

  uint8_t _addr{PDB_ADS1115_ADDR};
  uint8_t _fails{0};
  bool _ok{false};
};

class PdbPcf8574 {
public:
  // Keep the rail bits of knownLatch (the PCF holds its latch across ESP resets) and write every
  // other bit high: P4 released, P2/P3/P7 sense inputs quasi-bidirectional. The pins are never
  // read back for this (2.2k pull-up vs 4.7k into a BC337 base reads ~2.47 V against VIH 2.31 V).
  bool begin(uint8_t addr, uint8_t keepMask, uint8_t knownLatch) {
    _addr = addr;
    _ok = Protocol::i2cProbe(addr);
    if (!_ok) return false;
    _latch = (uint8_t)((knownLatch & keepMask) | (uint8_t)~keepMask);
    return flush();
  }

  uint8_t latch() const { return _latch; }

  // Read the pin levels. Input pins (P3/P7 sense) stay latched high: begin() only keeps the rail
  // bits, so every other bit, inputs included, is written 1 (quasi-bidirectional weak pull-up).
  bool readPort(uint8_t &port) {
    if (Wire.requestFrom((int)_addr, 1) != 1) {
      Protocol::recordI2cError();
      return false;
    }
    port = (uint8_t)Wire.read();
    return true;
  }

  bool ok() const { return _ok; }
  bool isHigh(uint8_t b) const { return (_latch >> b) & 0x01; }

  bool setBit(uint8_t b, bool high) {
    uint8_t next = high ? (uint8_t)(_latch | (1u << b)) : (uint8_t)(_latch & ~(1u << b));
    if (next == _latch && !_dirty) return true;
    _latch = next;
    return flush();
  }

  // Retry a write that failed earlier (called from the power tick).
  void retry() {
    if (_dirty) flush();
  }

private:
  bool flush() {
    Wire.beginTransmission(_addr);
    Wire.write(_latch);
    uint8_t st = Wire.endTransmission();
    Protocol::recordWireStatus(st);
    _dirty = (st != 0);
    _fails = _dirty ? (uint8_t)min(255, _fails + 1) : 0;
    _ok = (_fails < 8);
    return !_dirty;
  }

  uint8_t _addr{PDB_PCF8574_ADDR};
  uint8_t _latch{0xFF};
  uint8_t _fails{0};
  bool _dirty{false};
  bool _ok{false};
};

#endif // SENTRY_PERIPHERALS_PDB_BUS_H
