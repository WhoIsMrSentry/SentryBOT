#ifndef SENTRY_PERIPHERALS_RFID_READER_H
#define SENTRY_PERIPHERALS_RFID_READER_H

#include <Arduino.h>
#include "../xConfig.h"

#if RFID_ENABLED
#include <SPI.h>
#include <MFRC522.h>

class RfidReader {
public:
  void begin(uint8_t ssPin, uint8_t rstPin) {
    pinMode(ssPin, OUTPUT);
    digitalWrite(ssPin, HIGH);
#if defined(ARDUINO_ARCH_ESP32)
    SPI.begin(SPI_SCK_PIN, SPI_MISO_PIN, SPI_MOSI_PIN, ssPin);
#else
    SPI.begin();
#endif
    _mfrc = new MFRC522(ssPin, rstPin);
    _mfrc->PCD_Init();
    _lastUid = "";
    _lastSeenMs = 0;
    _lastEventMs = 0;
  }

  // Returns true when a new (or repeat-interval-expired) UID is read.
  bool poll() {
    if (!_mfrc) return false;
    if (!_mfrc->PICC_IsNewCardPresent() || !_mfrc->PICC_ReadCardSerial()) return false;

    String uid = uidToHex(_mfrc->uid);
    unsigned long now = millis();
    bool isNew = false;
    if (uid != _lastUid) {
      isNew = true;
    } else if ((long)(now - _lastEventMs) >= (long)RFID_REPEAT_MS) {
      isNew = true;
    }

    _lastUid = uid;
    _lastSeenMs = now;

    _mfrc->PICC_HaltA();
    _mfrc->PCD_StopCrypto1();

    if (isNew) {
      _lastEventMs = now;
      return true;
    }
    return false;
  }

  const String &lastUid() const { return _lastUid; }

private:
  static String uidToHex(const MFRC522::Uid &u) {
    String s;
    for (byte i = 0; i < u.size; i++) {
      if (u.uidByte[i] < 16) s += "0";
      s += String(u.uidByte[i], HEX);
    }
    s.toUpperCase();
    return s;
  }

  MFRC522 *_mfrc{nullptr};
  String _lastUid;
  unsigned long _lastSeenMs{0};
  unsigned long _lastEventMs{0};
};
#endif

#endif // SENTRY_PERIPHERALS_RFID_READER_H
