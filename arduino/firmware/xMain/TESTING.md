SentryBOT ESP32-S3 N16R8 Firmware — Test Talimatları

Amaç
- Tek kart ESP32-S3 N16R8 üzerinde gerçek zamanlı aktüatör/sensör güvenliğini (`esp_task_wdt`, E-STOP, non-blocking ultrasonik, interrupt Hall PID), NVS Preferences kalıcılığını, GPIO 48 NeoPixel durum göstergesini ve HTTP/Web Dashboard uçlarını doğrulamak.

Güvenlik Önlemleri (MUST)
1. Test sırasında tekerlekleri/şasiyi yerden kaldırın; motor sürücü akım limitini düşük başlatın.
2. `GPIO 21` (`PIN_STEPPER_ENABLE`) aktif-LOW ve kartta pull-up ile boot'ta pasif olmalıdır.
3. `5V` sensörlerin (`HC-SR04 ECHO -> GPIO 7`, `20x4 LCD I2C -> GPIO 8/9`) 3.3V seviye dönüşümünü ölçmeden besleme vermeyin.
4. `GPIO 26–37` (Flash & Octal PSRAM) pinlerine hiçbir sinyal bağlanmadığından emin olun.
5. Pan (`GPIO 42`) ve Tilt (`GPIO 47`) servolarının `V+` gücü harici `5 V BEC` üzerinden verilmeli ve `GND` ESP32-S3 ile ortaklanmalıdır (`3.3 V` pininden servo beslemeyin).

Derleme Doğrulaması (Arduino CLI)
```powershell
arduino-cli compile --fqbn esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,PartitionScheme=app3M_fat9M_16MB arduino/firmware/xMain
arduino-cli compile --fqbn esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,PartitionScheme=app3M_fat9M_16MB --build-property "build.extra_flags=-DLCD_ENABLED=0" arduino/firmware/xMain
```

HTTP & Web Dashboard Testleri (Wi-Fi)
1. Tarayıcıdan `http://sentrybot-2.local:8080/` (veya seri konsolda yazan IP) adresini açın.
2. Üst başlıktaki **LED** butonuna basın (`GPIO 48` 3 sn rainbow test animasyonu göstermeli).
3. **Web Keepalive (HB)** anahtarını açıp sırasıyla `STAND`, servo slider'ları, `EMERGENCY STOP` ve `RE-ARM` kontrollerini doğrulayın.
4. API testi:
   - `GET /healthz` -> `"board":"esp32s3-n16r8"`, `"led_pin":48`, `"psram_size"` > 0
   - `POST /request` ile `{"cmd":"hello","seq":1}` -> aynı `seq` ile yanıt dönmeli
   - `POST /request` ile `{"cmd":"pid_status","id":0,"seq":2}` -> `measured`, `target`, `stalled` dönmeli

Seri Komut Süpürme Testi (Type-C Portu ile İsteğe Bağlı)
```powershell
python .\scripts\serial_stepper_test.py --port COM4 --baud 115200 --id 0 --start 10 --stop 200 --step 10 --log pid_log.csv
```
