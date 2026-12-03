/*
 * SentryBOT — Arduino Mega 2560 PCA9685 Tekil Donanim Testi & Serial Terminal
 * =========================================================================
 * Amac: PCA9685 kartinda veya servolarda/beslemede sorun olup olmadigini
 *       ESP32-S3'ten bagimsiz olarak Arduino Mega 2560 uzerinden test etmek.
 *
 * Mega 2560 Baglantisi:
 *   PCA9685 VCC  -> Mega 5V (veya 3.3V)
 *   PCA9685 GND  -> Mega GND + Harici Servo Beslemesi GND (ORTAK GND SART!)
 *   PCA9685 SDA  -> Mega Pin 20 (SDA)
 *   PCA9685 SCL  -> Mega Pin 21 (SCL)
 *   PCA9685 V+   -> Harici Servo Gucu (5V - 6V, Mega 5V pininden besleme!)
 *   PCA9685 OE   -> Bos birak veya GND (HIGH verilirse tum kanallar kesilir)
 *
 * Varsayilan Servo Kanallari:
 *   CH14 = Pan, CH15 = Tilt, CH7 = Ear1, CH8 = Ear2
 *
 * Serial Monitor: 115200 baud, Satir sonu: Newline (\n) veya Both NL & CR
 */

#include <Arduino.h>
#include <Wire.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

static constexpr uint8_t REG_MODE1 = 0x00;
static constexpr uint8_t REG_MODE2 = 0x01;
static constexpr uint8_t REG_LED0_ON_L = 0x06;
static constexpr uint8_t REG_ALL_LED_OFF_H = 0xFD;
static constexpr uint8_t REG_PRESCALE = 0xFE;

static constexpr uint16_t SERVO_MIN_US = 500;
static constexpr uint16_t SERVO_MAX_US = 2500;
static constexpr float PWM_FREQ_HZ = 50.0f;

static constexpr uint8_t CH_PAN = 14;
static constexpr uint8_t CH_TILT = 15;
static constexpr uint8_t CH_EAR1 = 7;
static constexpr uint8_t CH_EAR2 = 8;

static uint8_t g_pcaAddr = 0x40;
static char g_cmdBuf[96];
static uint8_t g_cmdLen = 0;

static uint8_t i2cWriteReg(uint8_t addr, uint8_t reg, uint8_t val) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission();
}

static bool i2cReadReg(uint8_t addr, uint8_t reg, uint8_t &outVal) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  if (Wire.endTransmission() != 0) return false;
  if (Wire.requestFrom((int)addr, 1) != 1) return false;
  outVal = Wire.read();
  return true;
}

static bool pcaPing(uint8_t addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

static uint16_t usToTicks(uint16_t us) {
  long ticks = (long)us * 4096L / 20000L;
  if (ticks < 0) ticks = 0;
  if (ticks > 4095) ticks = 4095;
  return (uint16_t)ticks;
}

static bool pcaSetPwm(uint8_t ch, uint16_t on, uint16_t off) {
  if (ch > 15) return false;
  uint8_t base = REG_LED0_ON_L + 4 * ch;
  if (i2cWriteReg(g_pcaAddr, base,     (uint8_t)(on & 0xFF)) != 0) return false;
  if (i2cWriteReg(g_pcaAddr, base + 1, (uint8_t)((on >> 8) & 0x0F)) != 0) return false;
  if (i2cWriteReg(g_pcaAddr, base + 2, (uint8_t)(off & 0xFF)) != 0) return false;
  if (i2cWriteReg(g_pcaAddr, base + 3, (uint8_t)((off >> 8) & 0x0F)) != 0) return false;
  return true;
}

static bool pcaSetUs(uint8_t ch, uint16_t us) {
  us = (uint16_t)constrain((long)us, (long)SERVO_MIN_US, (long)SERVO_MAX_US);
  uint16_t ticks = usToTicks(us);
  bool ok = pcaSetPwm(ch, 0, ticks);
  Serial.print(F("CH"));
  Serial.print(ch);
  Serial.print(F(" -> "));
  Serial.print(us);
  Serial.print(F(" us (ticks="));
  Serial.print(ticks);
  Serial.println(ok ? F(") OK") : F(") I2C HATA!"));
  return ok;
}

static bool pcaSetDeg(uint8_t ch, int deg) {
  deg = constrain(deg, 0, 180);
  uint16_t us = (uint16_t)(SERVO_MIN_US + (long)(SERVO_MAX_US - SERVO_MIN_US) * deg / 180L);
  Serial.print(F("CH"));
  Serial.print(ch);
  Serial.print(F(" -> "));
  Serial.print(deg);
  Serial.print(F(" deg | "));
  return pcaSetUs(ch, us);
}

static bool pcaChannelOff(uint8_t ch) {
  if (ch > 15) return false;
  uint8_t base = REG_LED0_ON_L + 4 * ch;
  if (i2cWriteReg(g_pcaAddr, base,     0x00) != 0) return false;
  if (i2cWriteReg(g_pcaAddr, base + 1, 0x00) != 0) return false;
  if (i2cWriteReg(g_pcaAddr, base + 2, 0x00) != 0) return false;
  if (i2cWriteReg(g_pcaAddr, base + 3, 0x10) != 0) return false;
  return true;
}

static bool pcaInit() {
  Serial.print(F("[INIT] PCA9685 (0x"));
  if (g_pcaAddr < 16) Serial.print('0');
  Serial.print(g_pcaAddr, HEX);
  Serial.print(F(") ping... "));

  if (!pcaPing(g_pcaAddr)) {
    Serial.println(F("BULUNAMADI! (SDA=20, SCL=21, VCC, GND kontrol et)"));
    return false;
  }
  Serial.println(F("ACK OK"));

  uint8_t prescale = (uint8_t)floor(25000000.0f / 4096.0f / PWM_FREQ_HZ - 1.0f + 0.5f);
  i2cWriteReg(g_pcaAddr, REG_MODE2, 0x04);          // OUTDRV=1 totem-pole
  i2cWriteReg(g_pcaAddr, REG_ALL_LED_OFF_H, 0x00);  // Global full-off temizle
  i2cWriteReg(g_pcaAddr, REG_MODE1, 0x11);          // SLEEP=1 (prescale yazimi icin sart)
  i2cWriteReg(g_pcaAddr, REG_PRESCALE, prescale);
  i2cWriteReg(g_pcaAddr, REG_MODE1, 0x21);          // AI=1, SLEEP=0
  delay(5);
  i2cWriteReg(g_pcaAddr, REG_MODE1, 0xA1);          // RESTART=1, AI=1, ALLCALL=1

  uint8_t m1 = 0, m2 = 0, pre = 0;
  i2cReadReg(g_pcaAddr, REG_MODE1, m1);
  i2cReadReg(g_pcaAddr, REG_MODE2, m2);
  i2cReadReg(g_pcaAddr, REG_PRESCALE, pre);
  Serial.print(F("[INIT] MODE1=0x"));
  Serial.print(m1, HEX);
  Serial.print(F(" MODE2=0x"));
  Serial.print(m2, HEX);
  Serial.print(F(" PRESCALE="));
  Serial.println(pre);

  if (m1 & 0x10) {
    Serial.println(F("[UYARI] MODE1 hala SLEEP modunda! Chip arizali veya yazma basarisiz."));
    return false;
  }
  return true;
}

static void scanI2c() {
  Serial.println(F("[SCAN] I2C veri yolu taraniyor (Mega SDA=20, SCL=21)..."));
  uint8_t count = 0;
  for (uint8_t a = 1; a < 127; a++) {
    if (pcaPing(a)) {
      Serial.print(F("  -> Cihaz bulundu: 0x"));
      if (a < 16) Serial.print('0');
      Serial.print(a, HEX);
      if (a >= 0x40 && a <= 0x4F) Serial.print(F(" (olasi PCA9685)"));
      else if (a == 0x68 || a == 0x69) Serial.print(F(" (MPU6050 IMU)"));
      else if (a == 0x27 || a == 0x3F) Serial.print(F(" (I2C LCD)"));
      Serial.println();
      count++;
    }
  }
  if (count == 0) {
    Serial.println(F("  -> HICBIR I2C CIHAZ YOK! Kablo/pull-up/besleme kontrol et."));
  } else {
    Serial.print(F("[SCAN] Toplam cihaz: "));
    Serial.println(count);
  }
}

static void dumpRegs() {
  uint8_t m1 = 0, m2 = 0, pre = 0;
  if (!i2cReadReg(g_pcaAddr, REG_MODE1, m1) ||
      !i2cReadReg(g_pcaAddr, REG_MODE2, m2) ||
      !i2cReadReg(g_pcaAddr, REG_PRESCALE, pre)) {
    Serial.println(F("[REGS] PCA9685 okunamadi (I2C yanit yok)."));
    return;
  }
  Serial.print(F("[REGS] Addr=0x"));
  Serial.print(g_pcaAddr, HEX);
  Serial.print(F(" MODE1=0x"));
  Serial.print(m1, HEX);
  Serial.print(F(" MODE2=0x"));
  Serial.print(m2, HEX);
  Serial.print(F(" PRESCALE="));
  Serial.println(pre);

  const uint8_t watchCh[4] = {CH_PAN, CH_TILT, CH_EAR1, CH_EAR2};
  for (uint8_t i = 0; i < 4; i++) {
    uint8_t ch = watchCh[i];
    uint8_t base = REG_LED0_ON_L + 4 * ch;
    uint8_t onL = 0, onH = 0, offL = 0, offH = 0;
    i2cReadReg(g_pcaAddr, base, onL);
    i2cReadReg(g_pcaAddr, base + 1, onH);
    i2cReadReg(g_pcaAddr, base + 2, offL);
    i2cReadReg(g_pcaAddr, base + 3, offH);
    uint16_t onVal = (uint16_t)onL | ((uint16_t)(onH & 0x0F) << 8);
    uint16_t offVal = (uint16_t)offL | ((uint16_t)(offH & 0x0F) << 8);
    bool fullOff = (offH & 0x10) != 0;
    Serial.print(F("  CH"));
    Serial.print(ch);
    Serial.print(F(": ON="));
    Serial.print(onVal);
    Serial.print(F(" OFF="));
    Serial.print(offVal);
    Serial.println(fullOff ? F(" [FULL_OFF]") : F(" [ACTIVE]"));
  }
}

static void sweepChannel(uint8_t ch, int loDeg, int hiDeg) {
  Serial.print(F("[SWEEP] CH"));
  Serial.print(ch);
  Serial.print(F(" ("));
  Serial.print(loDeg);
  Serial.print(F(".."));
  Serial.print(hiDeg);
  Serial.println(F(" deg)"));
  for (int d = loDeg; d <= hiDeg; d += 10) {
    pcaSetDeg(ch, d);
    delay(120);
  }
  for (int d = hiDeg; d >= loDeg; d -= 10) {
    pcaSetDeg(ch, d);
    delay(120);
  }
  pcaSetDeg(ch, 90);
}

static void printHelp() {
  Serial.println(F("\n=== Mega 2560 PCA9685 Servo Test Komutlari ==="));
  Serial.println(F("  scan              -> I2C veri yolunu tara (0x01..0x7E)"));
  Serial.println(F("  init              -> PCA9685 baslat (50 Hz, MODE2=0x04)"));
  Serial.println(F("  regs              -> MODE1/MODE2/PRESCALE + CH14/15/7/8 oku"));
  Serial.println(F("  addr <hex>        -> I2C adres sec (orn: addr 40 veya addr 0x41)"));
  Serial.println(F("  ch <0..15> <deg>  -> Kanala aci gonder (kisayol: 14 120)"));
  Serial.println(F("  us <0..15> <us>   -> Kanala dogrudan PWM us gonder (500..2500)"));
  Serial.println(F("  pan <deg>         -> CH14 Pan (30..150 arasi guvenli)"));
  Serial.println(F("  tilt <deg>        -> CH15 Tilt (60..120 arasi guvenli)"));
  Serial.println(F("  ear1 <deg>        -> CH7 Kulak 1 (0..180)"));
  Serial.println(F("  ear2 <deg>        -> CH8 Kulak 2 (0..180)"));
  Serial.println(F("  center            -> CH14, CH15, CH7, CH8 -> 90 derece"));
  Serial.println(F("  sweep <ch|all>    -> Yumusak ileri-geri hareket testi"));
  Serial.println(F("  off <ch|all>      -> Kanal PWM'ini kapat (FULL_OFF)"));
  Serial.println(F("  help              -> Bu menuyu goster\n"));
}

static void handleLine(char *line) {
  while (*line == ' ' || *line == '\t') line++;
  if (*line == '\0') return;

  char *cmd = strtok(line, " \t");
  if (!cmd) return;

  if (strcasecmp(cmd, "help") == 0 || strcmp(cmd, "?") == 0) {
    printHelp();
  } else if (strcasecmp(cmd, "scan") == 0) {
    scanI2c();
  } else if (strcasecmp(cmd, "init") == 0) {
    pcaInit();
  } else if (strcasecmp(cmd, "regs") == 0) {
    dumpRegs();
  } else if (strcasecmp(cmd, "addr") == 0) {
    char *aStr = strtok(NULL, " \t");
    if (!aStr) { Serial.println(F("Kullanim: addr 0x40")); return; }
    long v = strtol(aStr, NULL, 16);
    if (v >= 0x08 && v <= 0x77) {
      g_pcaAddr = (uint8_t)v;
      Serial.print(F("Yeni adres: 0x"));
      Serial.println(g_pcaAddr, HEX);
      pcaInit();
    } else {
      Serial.println(F("Gecersiz I2C adres (0x08..0x77)"));
    }
  } else if (strcasecmp(cmd, "center") == 0) {
    pcaSetDeg(CH_PAN, 90);
    pcaSetDeg(CH_TILT, 90);
    pcaSetDeg(CH_EAR1, 90);
    pcaSetDeg(CH_EAR2, 90);
  } else if (strcasecmp(cmd, "pan") == 0) {
    char *dStr = strtok(NULL, " \t");
    if (!dStr) { Serial.println(F("Kullanim: pan 90")); return; }
    pcaSetDeg(CH_PAN, constrain(atoi(dStr), 30, 150));
  } else if (strcasecmp(cmd, "tilt") == 0) {
    char *dStr = strtok(NULL, " \t");
    if (!dStr) { Serial.println(F("Kullanim: tilt 90")); return; }
    pcaSetDeg(CH_TILT, constrain(atoi(dStr), 60, 120));
  } else if (strcasecmp(cmd, "ear1") == 0) {
    char *dStr = strtok(NULL, " \t");
    if (!dStr) { Serial.println(F("Kullanim: ear1 90")); return; }
    pcaSetDeg(CH_EAR1, atoi(dStr));
  } else if (strcasecmp(cmd, "ear2") == 0) {
    char *dStr = strtok(NULL, " \t");
    if (!dStr) { Serial.println(F("Kullanim: ear2 90")); return; }
    pcaSetDeg(CH_EAR2, atoi(dStr));
  } else if (strcasecmp(cmd, "ch") == 0) {
    char *cStr = strtok(NULL, " \t");
    char *dStr = strtok(NULL, " \t");
    if (!cStr || !dStr) { Serial.println(F("Kullanim: ch 14 90")); return; }
    pcaSetDeg((uint8_t)atoi(cStr), atoi(dStr));
  } else if (strcasecmp(cmd, "us") == 0) {
    char *cStr = strtok(NULL, " \t");
    char *uStr = strtok(NULL, " \t");
    if (!cStr || !uStr) { Serial.println(F("Kullanim: us 14 1500")); return; }
    pcaSetUs((uint8_t)atoi(cStr), (uint16_t)atol(uStr));
  } else if (strcasecmp(cmd, "sweep") == 0) {
    char *arg = strtok(NULL, " \t");
    if (!arg || strcasecmp(arg, "all") == 0) {
      sweepChannel(CH_PAN, 60, 120);
      sweepChannel(CH_TILT, 70, 110);
      sweepChannel(CH_EAR1, 45, 135);
      sweepChannel(CH_EAR2, 45, 135);
    } else {
      uint8_t ch = (uint8_t)constrain(atoi(arg), 0, 15);
      sweepChannel(ch, 60, 120);
    }
  } else if (strcasecmp(cmd, "off") == 0) {
    char *arg = strtok(NULL, " \t");
    if (!arg || strcasecmp(arg, "all") == 0) {
      for (uint8_t c = 0; c < 16; c++) pcaChannelOff(c);
      Serial.println(F("[OFF] Tum kanallar (0..15) FULL_OFF yapildi."));
    } else {
      uint8_t ch = (uint8_t)constrain(atoi(arg), 0, 15);
      pcaChannelOff(ch);
      Serial.print(F("[OFF] CH"));
      Serial.print(ch);
      Serial.println(F(" kapatildi."));
    }
  } else if (cmd[0] >= '0' && cmd[0] <= '9') {
    char *dStr = strtok(NULL, " \t");
    if (!dStr) { Serial.println(F("Kisayol kullanim: 14 90")); return; }
    pcaSetDeg((uint8_t)atoi(cmd), atoi(dStr));
  } else {
    Serial.print(F("Bilinmeyen komut: "));
    Serial.println(cmd);
    Serial.println(F("'help' yazarak komut listesini gorebilirsiniz."));
  }
}

void setup() {
  Serial.begin(115200);
  while (!Serial && millis() < 1500) {}

  Wire.begin();
  Wire.setClock(100000UL);
#ifdef WIRE_HAS_TIMEOUT
  Wire.setWireTimeout(25000, true);
#endif

  Serial.println(F("\n============================================"));
  Serial.println(F(" SentryBOT Mega 2560 - PCA9685 Test Araci"));
  Serial.println(F("============================================"));
  scanI2c();
  if (pcaInit()) {
    pcaSetDeg(CH_PAN, 90);
    pcaSetDeg(CH_TILT, 90);
    pcaSetDeg(CH_EAR1, 90);
    pcaSetDeg(CH_EAR2, 90);
    dumpRegs();
  }
  printHelp();
}

void loop() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      g_cmdBuf[g_cmdLen] = '\0';
      handleLine(g_cmdBuf);
      g_cmdLen = 0;
    } else if (g_cmdLen < sizeof(g_cmdBuf) - 1) {
      g_cmdBuf[g_cmdLen++] = c;
    } else {
      g_cmdLen = 0;
      Serial.println(F("[ERR] Komut cok uzun."));
    }
  }
}
