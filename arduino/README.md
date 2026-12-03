# SentryBOT Single-Board Firmware (ESP32-S3 N16R8 Dual Type-C)

Bu dizin SentryBOT'un donanım kontrolcüsü yazılımını içerir. Proje eski çift kart (`ESP32 bridge + Arduino Mega 2560`) yapısından **tek kart ESP32-S3-WROOM-1 N16R8 (16 MB Flash, 8 MB Octal PSRAM, Çift Type-C)** mimarisine geçirilmiştir.

Ana ve tek sketch: [`arduino/firmware/xMain/xMain.ino`](firmware/xMain/xMain.ino)

---

## Mimari Özeti (Tek Kart Çift Çekirdek FreeRTOS)

- **Core 0 (`loop()` -> [`net/xWebServer.h`](firmware/xMain/net/xWebServer.h)):**
  - `WIFI_STA` (+ bağlantı yoksa opsiyonel `SentryBOT-S3` SoftAP fallback), `mDNS` (`sentrybot-2.local`)
  - HTTP API (`8080` & uyumluluk portu `80`): `GET /` (Modern Web Cockpit [`index.h`](firmware/xMain/index.h)), `GET /healthz`, `GET /state`, `POST /send`, `POST /request`, `POST /led`
  - Opsiyonel `X-API-Key` / `Bearer` token koruması (`local_config.h` içinden yapılandırılır)
- **Core 1 (`controlTask` -> [`xMain.ino`](firmware/xMain/xMain.ino)):**
  - Gerçek zamanlı hareket, yerleşik ESP32-S3 14-bit LEDC 50 Hz servo easing (`GPIO 42` Pan, `GPIO 47` Tilt; opsiyonel `PCA9685` `-DSERVO_USE_PCA9685=1`), `AccelStepper` + Hall Interrupt PID + Skate denge (`Kp/Ki/Kd`), kesmesiz interrupt ultrasonik (`HC-SR04`), asenkron 8x `DS18B20`, `MFRC522` SPI RFID, dual LEDC PWM Buzzer, `20x4` I2C LCD sanal menü, NVS kalibrasyon (`Preferences`) ve `3s` `esp_task_wdt` watchdog
- **Onboard Status NeoPixel (`GPIO 48`, [`peripherals/xStatusLed.h`](firmware/xMain/peripherals/xStatusLed.h)):**
  - Robotun anlık güvenlik/çalışma durumunu renk & animasyonla gösterir (`Overheat` kırmızı-turuncu flaş, `HB Timeout` kırmızı 2x flaş, `E-STOP` kırmızı, `Stall` turuncu-magenta, `Obstacle` sarı, `Calibrating` cyan-mor, `Drive` zümrüt yeşil, `HeadTrack` turkuaz, `Ready` cyan nefes, `Standby` kısık amber).

---

## Çift Type-C Port Kullanımı
1. **Type-C #1 (Native USB OTG — `GPIO 19/20`):** USB flashlama veya USB-CDC log/NDJSON testleri
2. **Type-C #2 (USB-UART0 Bridge — `GPIO 43/44`):** Klasik USB-UART flashlama ve seri debug log izleme
3. **Üretim Pi Bağlantısı:** Wi-Fi HTTP (`esp_http`, `http://sentrybot-2.local:8080`, `modules/arduino_serial/config/config.yml`)

> **Güvenlik Notu:** `N16R8` modülünde dahili Flash (`GPIO 26–32`) ve **Octal PSRAM (`GPIO 33–37`)** kullandığı için bu pinler [`xConfig.h`](firmware/xMain/xConfig.h) haritasında kesinlikle boş bırakılmıştır. Tüm pin ve çevre birimi kuralları [`PCB_AGENT_HANDOFF.md`](firmware/xMain/PCB_AGENT_HANDOFF.md) içinde belgelenmiştir.

---

## Kurulum ve Derleme

1. `arduino/firmware/xMain/local_config.h.example` dosyasını `local_config.h` olarak kopyalayıp `WIFI_SSID`, `WIFI_PASS` ve (isteğe bağlı) `BRIDGE_AUTH_TOKEN` değerlerini girin (`local_config.h` git dışındadır).
2. Arduino IDE / `arduino-cli` kart seçimi:
   - Kart: **ESP32S3 Dev Module** (`esp32:esp32:esp32s3`)
   - Flash Size: **16MB (128Mb)** | PSRAM: **OPI PSRAM**
3. Gerekli Kütüphaneler: `Adafruit_NeoPixel`, `IRremote`, `ArduinoJson`, `Adafruit_MPU6050`, `AccelStepper`, `MFRC522`, `LiquidCrystal_I2C`, `OneWire`, `DallasTemperature` (Doğrudan 50 Hz servo PWM yerleşik ESP32-S3 LEDC donanım zamanlayıcısı kullanır; harici `ESP32Servo` gerekmez)
4. Derleme örneği (`arduino-cli`):
```powershell
arduino-cli compile --fqbn esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,PartitionScheme=app3M_fat9M_16MB arduino/firmware/xMain
```

---

## Temel Komutlar (HTTP `/request` & `/send` veya USB Debug Serial)
- Bağlantı / Kimlik: `{"cmd":"hello"}` (`board: "esp32s3-n16r8"`, `led_pin: 48`, `features` dahil)
- Heartbeat: `{"cmd":"hb"}`
- Acil Stop / Yeniden Kur: `{"cmd":"estop"}` · `{"cmd":"estop_clear"}`
- Dahili NeoPixel Test / Parlaklık: `{"cmd":"status_led","mode":"test","ms":3000,"brightness":60}`
- Servo / Poz (Pan `GPIO 42`, Tilt `GPIO 47`; index 2/3 sanal): `{"cmd":"set_servo","index":0,"deg":90}` · `{"cmd":"set_pose","pose":[90,90,90,90],"duration_ms":800}`
- Stepper & PID: `{"cmd":"stepper","id":0,"mode":"vel","value":200}` · `{"cmd":"pid_enable","id":0,"enable":true}` · `{"cmd":"pid_set","id":0,"kp":1.0,"ki":0.0,"kd":0.05,"target":150}`
- 20x4 LCD: `{"cmd":"lcd","l1":"Satir 1","l2":"Satir 2","overlay":true}` · `{"cmd":"lcd","overlay":true,"restore":true}`
- Lazer / Buzzer / Sensör: `{"cmd":"laser","both":true,"on":true}` · `{"cmd":"cute","name":"happy"}` · `{"cmd":"imu_read"}` · `{"cmd":"temp_read"}` · `{"cmd":"ultra_read"}` · `{"cmd":"rfid_last"}` · `{"cmd":"get_state"}`
