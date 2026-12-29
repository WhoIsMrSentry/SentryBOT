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
2. **Ayarlar → Robot şifresi** alanına `BRIDGE_AUTH_TOKEN` değerini girin.
3. Sırasıyla Kalk / Otur, kafa yönü, **ACİL DURDUR** ve **ROBOTU YENİDEN KUR** düğmelerini doğrulayın. Sürüş kolunu bırakınca ve tarayıcı sekmesini kapatınca tekerler durmalıdır.
4. API testi:
   - `GET /healthz` -> `"board":"esp32s3-n16r8"`, `"led_pin":48`, `"psram_size"` > 0
   - `POST /request` ile `{"cmd":"hello","seq":1}` -> aynı `seq` ile yanıt dönmeli
   - `POST /request` ile `{"cmd":"pid_status","id":0,"seq":2}` -> `measured`, `target`, `stalled` dönmeli

Masa Testi: Menü, Web ve Güncelleme (tekerler havada)
| # | Deneme | Beklenen |
| --- | --- | --- |
| 1 | Karttaki acil stop düğmesine bas, bırak | Robot durur ve kilitli kalır; LCD ve web nedeni gösterir; motor çalışırken yoklama titreşim yapmaz |
| 2 | `estop` komutunu token olmadan yolla, sonra `estop_clear` | İlki durdurur, ikincisi 401/403 döner |
| 3 | Sürüş sayfasında ok tuşunu basılı tut, bırak | Yalnız basılıyken sürer; tekrar aralığı motoru kesintiye uğratmaz |
| 4 | Bütün menü sayfalarını gez | Satırlar ortalı, simgeler bozulmuyor, motor adımları aksamıyor |
| 5 | Kumanda öğret | 17 tuş kaydolur, yeniden başlatınca kalır |
| 6 | Robotu öne ve sağa eğ | Öne/arkaya ve yana değerlerinin işareti doğru; sensör sökülünce `YOK` |
| 7 | Kafayı sola, sağa, yukarı, aşağı çevir | Ekrandaki yönle aynı; sınırların dışına çıkmıyor |
| 8 | Teker hızı ve yol | `WHEEL_DIAMETER_MM` ölçülen çapla aynı, yol ölçümü tutuyor |
| 9 | Saat | İnternetle doğru; internetsiz Pi'den geliyor |
| 10 | Olay kaydı | İlk açılışta bölüm biçimlenir; yeniden başlattıktan sonra eski satırlar duruyor |
| 11 | Webden güncelleme; sonra ağa bağlanamayan bir sürüm yükleyip robotu yeniden başlat | İlki kalıcı olur, ikincisinde eski sürüm geri gelir |
| 12 | OLED: Denge, Mesafe, Web adresi | Ufuk, grafik ve QR görünür; sigorta arızasında güç sayfası döner |
| 13 | Yedek I²C sensörleri | Takınca `30 s` içinde bulunur, değerler makul |
| 14 | Webden İleri, Geri, Sola, Sağa (tekerler havada) | İleri giderken paletin alt kısmı geriye kayar; sağa dönerken sol palet ileri gider. Ters dönen motorda, güç kapalıyken bir bobin çiftinin iki telini yer değiştir |

Seri Komut Süpürme Testi (Type-C Portu ile İsteğe Bağlı)
```powershell
python .\scripts\serial_stepper_test.py --port COM4 --baud 115200 --id 0 --start 10 --stop 200 --step 10 --log pid_log.csv
```
