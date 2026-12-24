// I2C bus inventory (GPIO8/9): names the known board chips, identifies the Ana Kart spare 3.3 V
// sensor sockets by a read-only ID register (presence only, no drivers) and lists unknown addresses.
#ifndef SENTRY_PERIPHERALS_I2C_SCAN_H
#define SENTRY_PERIPHERALS_I2C_SCAN_H

#include <Arduino.h>
#include <Wire.h>
#include "../xConfig.h"
#include "../xProtocol.h"

namespace I2cScan {

static inline int readReg(uint8_t addr, uint8_t reg) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  if (Wire.endTransmission() != 0) return -1;
  if (Wire.requestFrom((int)addr, 1) != 1) return -1;
  return Wire.read();
}

static inline const char *boardDevice(uint8_t addr) {
  if (addr == PDB_PCF8574_ADDR) return "pdb_pcf8574";
  if (addr == PDB_ADS1115_ADDR) return "pdb_ads1115";
  if (addr == PDB_OLED_ADDR) return "pdb_oled";
  if (addr == IMU_I2C_ADDR || addr == 0x69) return "mpu6050";
#if SERVO_USE_PCA9685
  if (addr == PCA9685_ADDR || addr == 0x70) return "pca9685";
#endif
  if (addr == LCD_I2C_ADDR || addr == 0x27 || addr == 0x3F) return "lcd";
  return nullptr;
}

// VL53L0X model ID 0xC0 = 0xEE; QMC5883L chip ID 0x0D = 0xFF; BME280/BMP280/BME680 chip ID 0xD0.
static inline const char *spareSensor(uint8_t addr) {
  switch (addr) {
    case 0x29: return readReg(addr, 0xC0) == 0xEE ? "vl53l0x" : nullptr;
    case 0x0D: return readReg(addr, 0x0D) == 0xFF ? "qmc5883l" : nullptr;
    case 0x76:
    case 0x77: {
      int id = readReg(addr, 0xD0);
      return id == 0x60 ? "bme280" : (id == 0x58 ? "bmp280" : (id == 0x61 ? "bme680" : nullptr));
    }
    default: return nullptr;
  }
}

static constexpr uint8_t FIRST = 0x08, LAST = 0x77;

// null = something unknown answered at this address
static inline const char *identify(uint8_t addr) {
  const char *name = boardDevice(addr);
  return name ? name : spareSensor(addr);
}

static inline void printAddr(Print &out, uint8_t addr) {
  out.print(F("\"0x"));
  if (addr < 0x10) out.print('0');
  out.print(addr, HEX);
  out.print('"');
}

// Address-only probe of 0x08..0x77 (~25 ms). reply=true: command reply, else a boot info line.
static inline void report(Print &out, bool reply) {
  uint8_t unknown[16];
  uint8_t nUnknown = 0;
  bool first = true;
  out.print(reply ? F("{\"ok\":true,\"devices\":[") : F("{\"info\":\"i2c_scan\",\"devices\":["));
  for (uint8_t a = FIRST; a <= LAST; ++a) {
    if (!Protocol::i2cProbe(a)) continue;
    const char *name = identify(a);
    if (!name) {
      if (nUnknown < sizeof(unknown)) unknown[nUnknown++] = a;
      continue;
    }
    if (!first) out.print(',');
    first = false;
    out.print(F("{\"addr\":"));
    printAddr(out, a);
    out.print(F(",\"name\":\""));
    out.print(name);
    out.print(F("\"}"));
  }
  out.print(F("],\"unknown\":["));
  for (uint8_t i = 0; i < nUnknown; ++i) {
    if (i) out.print(',');
    printAddr(out, unknown[i]);
  }
  out.print(']');
  if (reply) Protocol::endJsonReply(out);
  else out.println('}');
}

} // namespace I2cScan

#endif // SENTRY_PERIPHERALS_I2C_SCAN_H
