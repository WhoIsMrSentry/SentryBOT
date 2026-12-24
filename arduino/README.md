# SentryBOT Single-Board Firmware (ESP32-S3 N16R8 Dual Type-C)

Bu dizin SentryBOT'un donanım kontrolcüsü yazılımını içerir. Proje eski çift kart (`ESP32 bridge + Arduino Mega 2560`) yapısından **tek kart ESP32-S3-WROOM-1 N16R8 (16 MB Flash, 8 MB Octal PSRAM, Çift Type-C)** mimarisine geçirilmiştir.

Ana ve tek sketch: [`arduino/firmware/xMain/xMain.ino`](firmware/xMain/xMain.ino)

---

## Mimari Özeti (Tek Kart Çift Çekirdek FreeRTOS)

- **Core 0 (`webTask` -> [`net/xWebServer.h`](firmware/xMain/net/xWebServer.h), Wi-Fi yığınının yanında; Arduino `loop()` Core 1'de boşta bekler):**
  - `WIFI_STA` (+ ev ağı koptuğunda **yalnızca `WIFI_AP_PASS` (≥8 karakter) tanımlıysa** `SentryBOT-S3` SoftAP; STA geri gelince AP kapanır, şifresiz AP hiç açılmaz), `mDNS` (`sentrybot-2.local`)
  - HTTP API (`8080` & uyumluluk portu `80`): `GET /` (web kokpiti, bkz. [Web kokpiti](#web-kokpiti)), `GET /healthz`, `GET /state`, `GET /events`, `GET /panel` + `GET /info` + `GET /settings` (kokpit verileri), `GET /log` (olay kaydı), `POST /send`, `POST /request`, `POST /led`, `POST /update` (yazılım güncelleme)
  - `X-API-Key` / `Bearer` token (`BRIDGE_AUTH_TOKEN`, `local_config.h`): ayarlıysa her POST onu ister, yalnız `estop` istemez (durdurmak herkese açık, yeniden kurmak değil) ve diğer komutların önüne geçer; **boşsa hareket / güç / lazer / ayar / güncelleme / `estop_clear` komutları HTTP 403 (`auth_token_not_configured`) ile reddedilir** ve seri loga `http_cmd_refused_no_token` yazılır; durum/okuma komutları çalışır. Ayrıntı: [HTTP güvenliği](#http-güvenliği-ve-pi-bağlantısı).
- **Core 1 (`controlTask` -> [`xMain.ino`](firmware/xMain/xMain.ino), her geçişte 1 tick verir) + StepGen donanım zamanlayıcı ISR'si ([`actuators/xStepGen.h`](firmware/xMain/actuators/xStepGen.h), `20 kHz`):**
  - **STEP darbeleri döngüden bağımsız**: zamanlayıcı ISR'si (IRAM, tam sayı faz akümülatörü, doğrudan GPIO yazmaçları) adım üretir; hız rampası (hız modunda `STEPPER_VEL_ACCEL` slew limiti), konum hedefleri (trapez profil, ISR hedefte tam durur), Hall PID (darbe periyodundan hız) ve homing görev bağlamında kalır. Bu yüzden döngüdeki engelleyici işler artık adım kaçırtmaz; yine de RFID `≤5 Hz` ve sürüş sırasında hiç yoklanmaz, LCD yalnızca değişen hücreleri geçiş başına birkaç karakter yazar, DS18B20 her geçişte tek prob okur.
  - Gerçek zamanlı hareket, yerleşik ESP32-S3 14-bit LEDC 50 Hz servo (ivme sınırlı yumuşatma [`actuators/xServoEase.h`](firmware/xMain/actuators/xServoEase.h), boşta kendini tekrarlamayan salınım [`app/xIdleMotion.h`](firmware/xMain/app/xIdleMotion.h); `GPIO 42` Pan, `GPIO 47` Tilt; opsiyonel `PCA9685` `-DSERVO_USE_PCA9685=1`), `AccelStepper` + Hall enkoder PID + Skate denge (`Kp/Ki/Kd`), kesmesiz interrupt ultrasonik (`HC-SR04`), asenkron 8x `DS18B20`, `MFRC522` SPI RFID, dual LEDC PWM Buzzer, `20x4` I2C LCD menüsü (bkz. [LCD menüsü](#lcd-menüsü-ve-kumanda)), NVS kalibrasyon (`Preferences`), güç kartı telemetrisi + pil politikası ([`app/xPowerManager.h`](firmware/xMain/app/xPowerManager.h)) ve `3s` `esp_task_wdt` watchdog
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
3. Gerekli Kütüphaneler: `Adafruit_NeoPixel`, `IRremote`, `ArduinoJson`, `Adafruit_MPU6050`, `AccelStepper`, `MFRC522`, `LiquidCrystal_I2C`, `OneWire`, `DallasTemperature`, `Adafruit_SSD1306` + `Adafruit_GFX` (PDB OLED) (Doğrudan 50 Hz servo PWM yerleşik ESP32-S3 LEDC donanım zamanlayıcısı kullanır; harici `ESP32Servo` gerekmez)
4. Bölüm düzeni `app3M_fat9M_16MB` olmalıdır (iki uygulama yuvası + olay kaydı için FFat). Derleme örneği (`arduino-cli`):
```powershell
arduino-cli compile --fqbn esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,PartitionScheme=app3M_fat9M_16MB arduino/firmware/xMain
```

---

## Temel Komutlar (HTTP `/request` & `/send` veya USB Debug Serial)
- Bağlantı / Kimlik: `{"cmd":"hello"}` (`board: "esp32s3-n16r8"`, `led_pin: 48`, `features` dahil)
- Heartbeat: `{"cmd":"hb"}`
- Acil Stop / Yeniden Kur: `{"cmd":"estop"}` · `{"cmd":"estop_clear"}` (tarayıcı `"src":"web"` ekler: yeniden kurmak Pi bağlantısı sayılmaz)
- Ayarlar: `{"cmd":"settings_get"}` · `{"cmd":"settings_set","set":{"speed":700,"avoid":1}}` · Saat (UTC saniye): `{"cmd":"time_set","epoch":1766669400}`
- Menü: `{"cmd":"menu_goto","menu":"ultra"}` (sayfa adları: `app/menu/xMenuTypes.h` `PAGE_NAMES`) · `{"cmd":"ir_key","key":"UP","repeat":true}` · `{"cmd":"menu_act","act":"cal_imu"}` (`app/xMenuBridge.h` `menuActFrom`)
- Dahili NeoPixel Test / Parlaklık: `{"cmd":"status_led","mode":"test","ms":3000,"brightness":60}`
- Servo / Poz (Pan `GPIO 42`, Tilt `GPIO 47`; index 2/3 sanal): `{"cmd":"set_servo","index":0,"deg":90}` · `{"cmd":"set_pose","pose":[90,90,90,90],"duration_ms":800}`
- Stepper & PID: `{"cmd":"stepper","id":0,"mode":"vel","value":200}` · `{"cmd":"pid_enable","id":0,"enable":true}` · `{"cmd":"pid_set","id":0,"kp":1.0,"ki":0.0,"kd":0.05,"target":150}`
- Sürüş / dönüş (`sit` modu gerekir, ya da `"sit":true`; yapamıyorsa hata döner: `estopped`, `not_in_sit_mode`, `motor_rail_off`, `motor_fuse_blown`): `{"cmd":"drive","value":300}` · yenilenmezse kendiliğinden duran sürüş `{"cmd":"drive","value":300,"turn":0,"ttl_ms":500}` (`100–5000`) · **dur = `{"cmd":"drive","value":0}`** (rampalı durur, e-stop kilitlemez) · göreli hareket `{"cmd":"move","left":400,"right":400,"speed":600}` · yerinde dönüş (pozitif = sağ) `{"cmd":"move","left":300,"right":-300}` (Pi: `build_turn_cmd`). Tekrarlanan `move` adımları üst üste ekler; skate sürüşünü iptal ettiği için ezilmez.
- 20x4 LCD: `{"cmd":"lcd","l1":"Satir 1","l2":"Satir 2","overlay":true}` · `{"cmd":"lcd","overlay":true,"restore":true}`
- Lazer / Buzzer / Sensör: `{"cmd":"laser","both":true,"on":true}` · `{"cmd":"cute","name":"happy"}` · `{"cmd":"imu_read"}` · `{"cmd":"temp_read"}` · `{"cmd":"ultra_read"}` · `{"cmd":"rfid_last"}` · `{"cmd":"get_state"}`
- Güç kartı: `{"cmd":"power_status"}` · `{"cmd":"power_rail","rail":"motor","on":false}` · `{"cmd":"power_rail","rail":"pi","on":true}` · `{"cmd":"power_pi_off","delay_ms":20000}` · `{"cmd":"power_cal","rail":"motor"}` · `{"cmd":"fan","auto":true}` · `{"cmd":"fan","duty":60}` · `{"cmd":"menu_goto","menu":"power"}` · `{"cmd":"i2c_scan"}`

---

## LCD menüsü ve kumanda

Menü yalnız IR kumandayla (ve web'deki kopyasıyla) yönetilir. 41 sayfa var; bütün satırlar iki yandan ortalıdır, seçili satır `→ ... ←` ile gösterilir. LCD'de ş, ğ, ı gibi harfler yoktur.

| Tuş | Görev |
| --- | --- |
| `OK` | Gir, onayla, kaydet |
| ▲ ▼ | Satır seç (basılı tutunca kayar) |
| ◀ ▶ | Değeri değiştir (basılı tutunca hızlanır); ana ekranda Özet / Yüz / Saat |
| `#` / `*` | Bir geri / ana ekran |
| `1–8` | Ana ekranda ve ana menüde gruba doğrudan gir |
| `9` | Seçilebilir kısayol (Ayarlar → 9 tuşu) |
| `0` | **Acil stop** |

Sürüş sayfasında robot yalnız ok tuşu basılıyken gider (`MENU_DRIVE_TTL_MS`). Lazer açma, güç kesme, kalibrasyon ve fabrika ayarı `OK` ile onay ister. Yeni kumanda: Ayarlar → Kumanda öğret (17 tuş, NVS `sentryir`).

- **Kod:** `app/menu/` saf C++'tır ve PC'de derlenip denenir (`tests/firmware_host`, `test_lcd_menu.py`: her sayfa sığıyor mu, ortalı mı, en çok 8 özel karakter mi). Robota bağlayan kısım [`app/xMenuBridge.h`](firmware/xMain/app/xMenuBridge.h), ekrandaki veriyi toplayan [`app/xMenuFeed.h`](firmware/xMain/app/xMenuFeed.h).
- **Ayarlar:** tek tablo [`app/xSettings.h`](firmware/xMain/app/xSettings.h). LCD formu, web formu, `settings_get` / `settings_set` ve NVS (`sentryset`) buradan üretilir; varsayılanlar `xConfig.h`'dedir. Sınırlar Pi'de `command_validators.SETTINGS_BOUNDS` ile aynıdır (test denetler).
- **Saat:** robotta pilli saat yok. İnternet varsa SNTP'den, yoksa Pi'den (`time_set`, `clock_sync_s`) alır; öğrenene kadar `--:--` gösterir.
- **Pi'nin LCD yazıları:** menüde biri gezerken `overlay` yazıları atlanır (`lcd_skipped_pinned`).

## Web kokpiti

Adres: `http://sentrybot-2.local:8080` (LCD'de Ağ → Web adresi; güç kartı OLED'i aynı sayfada QR kodu gösterir). Bölümler: Kokpit, Ekran, Sensörler, Güç, Ses ve ışık, Ayarlar, Tanılama. LCD'nin canlı kopyası ve kumandası, basılı tutunca süren kol, kafa yönü, grafikler ve bütün ayarlar vardır. Türkçe / İngilizce, koyu / açık tema ve panel düzeni o tarayıcıda saklanır.

- **Kaynak:** [`web/cockpit.html`](firmware/xMain/web/cockpit.html). Her değişiklikten sonra `python tools/build_cockpit.py` çalıştırılır; sayfayı sıkıştırıp `index.h` dosyasını üretir (`test_web_cockpit.py` ikisinin aynı olduğunu ve sayfanın kullandığı her komutun robotta bulunduğunu denetler).
- **Sürüş:** kol `150 ms`'de bir `drive` yollar, `ttl_ms 500`; bağlantı koparsa robot kendi durur.
- **Olay kaydı:** olaylar ve alarmlar saatleriyle FFat bölümüne yazılır (`/events.txt`, dolunca `/events.old`, dosya başına `64 KB`). Yazma yalnız robot dururken yapılır. Tanılama → Kaydı indir.
- **Yazılım güncelleme:** Ayarlar → Yazılım güncelleme → derlenen `xMain.ino.bin`. Token şarttır; robot önce E-STOP'a geçer (`update`). Yeni sürüm ağa bağlı olarak `30 s` (`OTA_CONFIRM_MS`) çalışmadan onaylanmaz; ondan önce yeniden başlarsa eski sürüm geri gelir.

---

## Güç Kartı (PDB) Telemetrisi ve Pil Yönetimi

Kod: [`app/xPowerManager.h`](firmware/xMain/app/xPowerManager.h) (orkestrasyon), [`app/xPowerSource.h`](firmware/xMain/app/xPowerSource.h) (kaynak algılama), [`app/xBatteryModel.h`](firmware/xMain/app/xBatteryModel.h) (SoC), [`app/xPowerDisplay.h`](firmware/xMain/app/xPowerDisplay.h) (OLED/LCD), [`peripherals/xPdbBus.h`](firmware/xMain/peripherals/xPdbBus.h) (ADS1115 + PCF8574), [`peripherals/xPdbOled.h`](firmware/xMain/peripherals/xPdbOled.h), [`peripherals/xBodyFan.h`](firmware/xMain/peripherals/xBodyFan.h). Tüm eşik ve pinler [`xConfig.h`](firmware/xMain/xConfig.h) içindeki `PDB_*` / `FAN_*` bloğundadır.

| Donanım (I²C `GPIO 8/9`) | Adres | Kullanım |
| --- | --- | --- |
| `ADS1115` | `0x48` | `A0` Pi 5.1 V akımı, `A1` ortak 5 V akımı, `A2` motor rayı akımı (stepper'lar + servo XL4015 + `VIN EK`) (3× ACS712-30A, **5.20 V beslemeli ve oranlı**: sıfır `2600 mV`, `68.6 mV/A`; 10k/10k bölücü: `I = (2·Vadc − sıfır) / 68.6 mV/A`), `A3` giriş gerilimi (`100k/12k`: `V = Vadc·112/12`) |
| `PCF8574P` | `0x20` | Çıkışlar: `P0` motor rayı `VMOT / MOTOR VIN` (= giriş gerilimi; A4988 VMOT + `VIN EK` + kart üstü 6 V servo XL4015 `MOD_SERVO`; `P0` kapalıyken servolar da düşer), `P1` Pi 5.1 V, `P4` Pi 5 güç butonu (aktif-LOW darbe, PC817). Girişler (2.2k/3.3k, `1` = ray var): `P2` (pin 6) = `VMOT` (`F_12V` + ACS712 sonrası, PDB Rev 2.7), `P3` (pin 7) = `5V1_PI` (`F_PI` sonrası), `P7` (pin 12) = `5V_HEAD` (`F_HEAD` sonrası); `P5/P6` boş. `P0/P1` dışındaki tüm bitler latch'te hep `1` yazılır. Rev 2.7 yumuşak başlatma: açılış ~10–20 ms, kapanış ~200 ms (`PDB_RAIL_SETTLE_MS 450`). LCD otomatik taraması `0x20`'yi asla denemez. |
| `SSD1306` 0.96" | `0x3C` | PDB OLED güç sayfası |
| Gövde fanları | `GPIO 3` | 25 Hz LEDC PWM; 5 V 2 telli fanlar `5V_BODY` üzerinde (her zaman beslenir, `P0`'dan bağımsız), IRLZ44N düşük taraf; otomatik görev = gövde eğrisi (`35→50 °C`) ile dönüştürücü soğutucu eğrisinin (`45→65 °C`) büyüğü; `20–100 Hz` dışı derlenmez |
| HP adaptör kimliği | `GPIO 41` (1-Wire) | `J_DC_IN` pin 3 → 100k pull-down, 1k seri, 1N5819 3V3 kıskacı → `J_PWR_TELEM` pin 6 → `J_I2C_EXP` pin 6; DS18B20'lerle aynı hat |

- **Ölçüm:** ADS1115 tek-atış `128 SPS` ile 4 kanal sırayla, bloklamadan (~22 Hz tarama) okunur; zaman damgası başlatma yazımından **sonra** alınır ve `11 ms` beklenir (önceki kanalı okuma yok); okunamayan kanal içeren tarama atılır; ADS1115 hattan düşerse ölçümler `null` / `valid:false` olur ve `ads_missing` arızası kalkar (pil koruması kör kalır, donmuş değer gösterilmez); EMA filtreli (`PDB_FILTER_TAU_MS`). Giriş gücü = `V·I_motor + (5.1·I_pi + 5.0·I_5v) / 0.88`, giriş akımı = güç / V. Motor ACS712'si (`A2`) servo XL4015'i de kapsar (PDB Rev 2.5: servo dönüştürücü motor akım sensöründen sonra beslenir).
- **Sıfır kalibrasyonu:** Motor kanalının mutlak sıfırı her açılışta motor rayı kesilerek (`450 ms` yerleşme) ve ray `3 s` kapalı kaldığında bloklamadan yeniden ölçülür. Pi ve 5 V kanalları **motor sıfırına göre ofset** olarak saklanır (aynı 5.20 V besleme): ilk açılışta motor sıfırından tohumlanır ve her yeni motor sıfırı onları besleme kaymasına karşı ortak-mod olarak düzeltir. Pi ofseti yalnızca Pi rayı zaten kapalıyken öğrenilir (Pi açılışta **kesilmez**: PCF çıkışları güç gelince yüksek başlar), 5 V ofseti `{"cmd":"power_cal","rail":"5v"}` ile (ray yüksüzken). NVS: `pz2` (motor), `po0`/`po1` (ofsetler); nominalden `±250 mV` sapan motor sıfırı ve `±100 mV` üstü ofset reddedilir (`power_zero_rejected`). **Doğruluk:** 16-bit ADC çözünürlüğü `~4 mA`; gerçek hata sıfır ofsetinden gelir — motor sıfırı öğrenildikten sonra kanal başına tipik `±0.05–0.1 A` (ACS712 gürültüsü + ofset), Pi/5 V ofseti hiç öğrenilmediyse sensörler arası fark kadar (`≤ ±0.15 A`) sapabilir.
- **Kaynak algılama** (`src`: `adapter` / `battery` / `dc` / `unknown`, `basis`; **pil olarak tanınan kaynak, güç kesilene kadar pil kalır** — boşalırken 19–20 V'tan geçmesi onu adaptöre çevirmez): yük-kompanse gerilim HP penceresinde (`19.0–20.0 V`) ve pil profili aralığında değilse adaptör; yalnızca pil aralığındaysa pil; ikisinde de değilse `dc`. İkisine de uyuyorsa (ör. 5S/6S Li-ion) dakikalık kanıt toplanır: yük altında çökme direnci (`V–I` regresyonu) ve yük-kompanse gerilimin zamanla düşüşü (`≥3 mV/dk` → pil, düz → adaptör). Kanıt yetene kadar varsayım adaptördür (`basis: prior`, ekranda `?`) ve bu sürede pil politikası **hiçbir rayı kesmez**. **HP akıllı pin kimliği** (PDB Rev 2.4, `PDB_HPID_ENABLED 1`): açılışta 1-Wire aramasında aile `0x09`/`0x89` (DS2502 benzeri) bir çip bulunursa kaynak doğrudan HP adaptördür (`basis: hp_id`); çipin belleği `Read Memory 0xF0` ile okunur ve yazdırılabilir metni seri loga basılır (`{"info":"hp_id","rom":"...","crc_ok":true,"text":"HP ..."}`). Adaptör cevap vermezse gerilim imzası yedek olarak çalışır. Sıcaklık slotları kendi aramamızla yalnız DS18B20 ailelerinden doldurulur, böylece HP çipi bir sensör yerini almaz.
- **Pil profili:** `PDB_BATT_CHEMISTRY` (`PDB_CHEM_LIION` / `PDB_CHEM_LIFEPO4` / `PDB_CHEM_LEADACID`), `PDB_BATT_CELLS` (varsayılan `0`), `PDB_BATT_CAPACITY_MAH` (`0` = yalnız gerilim eğrisi). SoC = hücre başı dinlenme gerilimi eğrisi (yük çökmesi `I·R` ile geri eklenir); kapasite girilirse coulomb sayımı OCV tahminine yavaşça çekilir. Kalan süre (`tte_min`) kapatma eşiğine kadardır. **Kurşun-asit:** eğrinin `%0`'ı `11.8 V` (12 V akü) ve politika volt ile çalışır: uyarı `12.2 V`, motor kesme `12.0 V`, Pi kapatma `11.8 V` (dinlenme, `PDB_LEADACID_*_V_CELL`). **Profil yoksa ve kaynak adaptör değilse** (`src: dc`, `10 s` sürerse): `battery_profile_missing` arızası (olay + LCD/OLED `PROFIL YOK`, `10 dk`'da bir hatırlatma) ve ilk dinlenme geriliminden seçilen **muhafazakâr genel kesme** devreye girer: `≤ 14.6 V` → 12 V sınıfı (kurşun-asit / 3S Li-ion / 4S LiFePO4) `12.2 / 12.0 / 11.8 V`; üstü → Li-ion, hücre = `ceil(V/4.25)` (4–6), `3.60 / 3.50 / 3.40 V`/hücre (`power.batt.generic`, `generic_off_v`). Laboratuvar/şebeke DC kaynağı için `PDB_ASSUME_DC_SUPPLY 1` (uyarı ve kesme yok).
- **Düşük pil politikası** (pil ya da genel kesme, `10 s` debouncelu, yeniden başlatmaya kadar kilitli): uyarı → `power_warn` + LCD; motor kesme → E-STOP (`battery_low`) + motor rayı (`P0`); kapatma → `power_shutdown`, Pi çalışıyorsa (heartbeat canlı ya da Pi akımı `≥ 0.45 A`) güç butonuna darbe ve `45 s` sonra `P1` kesilir; **Pi zaten durmuşsa butona basılmaz** (basmak onu açardı), `3 s` sonra kesilir; ray zaten kapalıysa doğrudan geçilir (`power_pi_off`). Zamanlayıcı birincil yoldur; isteğe bağlı erken kesme (`PDB_PI_HALT_DETECT 1`) 8 s ortalama düşüşüne bakar. **Sonra en düşük tüketim:** fanlar kapanır, Wi-Fi kapanır, NeoPixel söner, LCD `PIL BITTI`, `30 s` sonra OLED kapatılıp ESP32 **deep sleep**'e girer (stepper ENABLE "kapalı" tutulur); her `300 s`'de uyanıp yalnızca girişi ölçer, kesme + `1.0 V` üstüne çıkmadıkça yeniden uyur. Pi kendi kapanışından önce `{"cmd":"power_pi_off","delay_ms":...}` isteyebilir (bu durumda ESP uyumaz).
- **Pi uyandırma ve EEPROM ayarları:** `{"cmd":"power_rail","rail":"pi","on":true}` ray kapalıysa rayı açar (Pi güç gelince açılır); ray açıksa durmuş Pi'yi `P4` butonu darbesiyle uyandırır (Pi çalışıyorsa, yani heartbeat canlıysa `pi_running` hatası döner, çünkü basmak kapatma başlatır). Kafa kartındaki opto LED'i Pi'nin kendi 3V3'ünden beslenir, bu yüzden Pi EEPROM'unda `POWER_OFF_ON_HALT=0` ve `PSU_MAX_CURRENT=5000` (`sudo rpi-eeprom-config --edit`), `/boot/firmware/config.txt` içinde `usb_max_current_enable=1` olmalıdır. Darbeden sonra `PDB_PI_WAKE_TIMEOUT_MS` (`90 s`) içinde heartbeat ya da Pi akımında `PDB_PI_WAKE_RISE_A` artış görülmezse firmware `P1`'i `3 s` kesip yeniden açar (`power_pi_cycle` olayı).
- **Sigorta / ray teşhisi** (`PCF8574` `P2` motor / `P3` Pi / `P7` kafa, `2 Hz`, `3` okuma debounce): `P7` düşük → `fuse_head_blown`; `P1` en az `2 s` açıkken `P3` düşük → `fuse_pi_blown`; `P0` en az `2 s` açıkken `P2` düşük → `fuse_motor_blown` (`F_12V` attı ya da anahtar açık kaldı; eski `0.05 A` akım tahmini kaldırıldı); `P0` `25 s` kapalıyken `P2` hâlâ yüksek → `motor_switch_stuck` (VMOT kapasitörleri yavaş boşalır, bu yüzden 8 s beklenir). Ayrıca `ads_missing` ve `battery_profile_missing`. Arıza başladığında olay Pi'ye gider, LCD'ye `POWER FAULT`, PDB OLED büyük satırda kısa başlık; düzelince `power_fault_cleared`. Sürüş komutları motor sigortası atıkken `motor_fuse_blown` hatası döner.
- **Dönüştürücü sıcaklıkları:** PDB'deki iki DS18B20 soketi (XL4016 soğutucuları) aynı 1-Wire hattındadır (`GPIO 41`). Her probun ROM'u açılışta `ds18_probe` olarak loglanır; `xConfig.h` `DS18_ROM_LABELS` (`"ROMHEX=conv_5v;ROMHEX=conv_pi"`) ile etiketlenir (etiketsizler eski konum adlarını korur). `conv` önekli problar gövde sıcaklığına katılmaz, `60 °C` gövde alarmı yerine `PDB_CONV_WARN_C` (`80 °C`) ile alarm verir (`sensor_alert`), en sıcağı `power.conv_c` olarak raporlanır ve fan dönüştürücü eğrisini (`FAN_CONV_ON_C 45 °C` → `FAN_CONV_FULL_C 65 °C`) sürer; `80 °C` üstünde OLED/LCD durum satırı `! DONUSTURUCU xxC` gösterir.
- **Ekranlar:** PDB OLED — adaptör: `Adaptör 19.5V`, `%100 42W`, yük çubuğu, `42W / 200W 2.15A`; pil: `Li-ion 6S 21.40V`, `%62 1.92A`, SoC çubuğu, `41W Kalan 2s15dk`. OLED tam kare yerine yalnız değişen 16 baytlık parçaları ~2 ms'lik I²C yazımlarıyla gönderir (sürüşte seyrekleşir). OLED, LCD'de Denge, Mesafe veya Web adresi sayfası açıkken ufuk çizgisini, mesafe grafiğini veya kokpitin QR kodunu gösterir; arıza varsa hep güç sayfası görünür ([`app/xOledPages.h`](firmware/xMain/app/xOledPages.h)).
- **Pi'ye aktarım:** `GET /state` → `power` nesnesi, `GET /healthz` → `power_src` / `power_policy` / `v_in` / `soc`, `{"cmd":"power_status"}` → `{"ok":true,"power":{...}}`, telemetri akışı → `src`, `v_in`, `p_in`, `soc`. Olaylar: `power_source`, `power_warn`, `power_motor_cut`, `power_shutdown`, `power_pi_off`, `power_pi_cycle`, `power_zero`, `power_zero_rejected`, `fuse_head_blown`, `fuse_pi_blown`, `fuse_motor_blown`, `motor_switch_stuck`, `ads_missing`, `battery_profile_missing`, `power_fault_cleared`; hepsi `GET /events?since=` üzerinden de Pi'ye ulaşır. Pi tarafı kontrat: [`modules/arduino_serial/contract.py`](../modules/arduino_serial/contract.py) (`build_power_*_cmd`, `build_fan_cmd`, `build_i2c_scan_cmd`, `validate_power_telemetry`, `validate_power_event`, `active_power_faults`), API: `GET /arduino/power`, `POST /arduino/power/rail/{motor|pi}?on=`, `POST /arduino/power/pi_off`, `POST /arduino/power/cal`, `POST /arduino/power/fan`.

---

## Hall Teker Enkoderleri (`GPIO 4/5`, JP_H0 / JP_H1)

- **JP_H0/1 `1-2` = analog (varsayılan, firmware `HALL_ANALOG_MODE 1`):** KY-024 / 49E doğrusal çıkışı (boşta `~1.65 V`, `1k/47nF` RC). Tek bir `esp_timer` her iki pini sabit `HALL_SAMPLE_HZ` (`2 kHz`) hızında ADC1 ile örnekler (en yüksek teker hızı `~2.7 dev/s × 4 mıknatıs ≈ 11 darbe/s`, yani mıknatıs geçişi başına ≥20 örnek; Core 0'ın `~%8`'i). Açılışta sensör başına `31` örneğin medyanı taban değer olur (nominalden `500` sayımdan fazla saparsa — açılışta mıknatıs karşıdaysa ya da sensör yoksa — nominal `2150` kullanılır, `hall_baseline` logu `ok:false`); mıknatıs yokken taban yavaşça izlenir. Sayım iki eşikli histerezisle yapılır: `|ADC − taban| ≥ HALL_ANALOG_TRIGGER` (`300`) olunca bir darbe sayılır, `≤ HALL_ANALOG_RELEASE` (`150`) altına inmeden ikincisi sayılmaz (her geçiş `2` ardışık örnekle onaylanır). Her iki kutup sayılır (`HALL_ANALOG_POLARITY 0`; `+1`/`-1` tek yön).
- **JP_H0/1 `2-3` = dijital (`HALL_ANALOG_MODE 0`):** LM393 açık-kollektör çıkışı (modülün kendi pull-up'ı; `INPUT_PULLUP` da açık), `RISING` kesmesi + `HALL_DEBOUNCE_MS` (`6 ms`) yazılım debounce.
- Sayaç tek yazıcılıdır (örnekleyici görev ya da ISR); `reset()` yalnız taban ofsetini taşır, böylece diğer çekirdekteki kontrol görevi sayaçla yarışmaz.

---

## I2C Envanteri ve Yedek Sensör Soketleri (`GPIO 8/9`)

Açılışta (`I2C_SCAN_ENABLED 1`) ve `{"cmd":"i2c_scan"}` ile (sürüş sırasında reddedilir, `~25 ms`) `0x08–0x77` adresleri yalnızca adreslenerek taranır: bilinen kart çipleri adlandırılır (`pdb_pcf8574 0x20`, `pdb_ads1115 0x48`, `pdb_oled 0x3C`, `mpu6050 0x68/0x69`, `lcd`), Ana Kart'taki iki yedek 3.3 V sensör soketi salt-okunur kimlik yazmacıyla tanınır ve okunur ([`peripherals/xSpareSensors.h`](firmware/xMain/peripherals/xSpareSensors.h); sonradan takılan sensör `30 s` içinde bulunur; değerler LCD'de Ek sensörler sayfasında ve kokpitte; `BME680` yalnız tanınır): `VL53L0X` `0x29` (`0xC0 = 0xEE`), `BME280/BMP280/BME680` `0x76/0x77` (`0xD0 = 0x60/0x58/0x61`), `QMC5883L` `0x0D` (`0x0D = 0xFF`); kalanlar `unknown` listesine yazılır (`{"info":"i2c_scan","devices":[...],"unknown":[...]}`). LCD otomatik taraması yalnızca LCD adreslerini dener (`0x27, 0x3F, 0x3E, 0x26, 0x21–0x25`): `0x20` (PDB PCF8574) ve sensör adresleri asla denenmez. Pi API: `GET /arduino/i2c/scan`.

---

## HTTP Güvenliği ve Pi Bağlantısı

1. **Token üret** (bir kez): `python -c "import secrets; print(secrets.token_urlsafe(24))"`.
2. **ESP:** `arduino/firmware/xMain/local_config.h.example` → `local_config.h` (git dışı) ve `BRIDGE_AUTH_TOKEN` ile `WIFI_AP_PASS` (≥8 karakter) doldur. Token boşsa ESP hareket / güç / lazer / `estop_clear` / `ir_key` komutlarını HTTP üzerinden reddeder (403); şifresiz SoftAP hiç açılmaz.
3. **Pi:** değeri ortam değişkenine koy: `SENTRYBOT_ESP_API_KEY=<token>` (değişken adı `modules/arduino_serial/config/config.yml` → `esp_api_key_env`). İstemci her isteğe `X-API-Key` ekler; değer loglanmaz, commit'lenmez. Anahtar yoksa servis açılışta bir uyarı yazar.
4. **Web kokpiti:** Ayarlar → Robot şifresi alanına aynı değeri gir (tarayıcının `localStorage`'ında kalır).

- **Heartbeat:** Pi `800 ms`'de bir `hb` gönderir; HTTP'de kendi kısa zaman aşımı (`1.0 s` + bağlantı `0.6 s`) ve bir hızlı tekrar ile, 120 s'lik hata duraklamasına takılmadan (`esp_heartbeat_*`). Böylece tek yavaş istek `HEARTBEAT_TIMEOUT_MS 4500`'ü aşmaz. Kart yokken onu yalnız `hb` arar: diğer komutlar beklemeden "kart cevap vermiyor" der, web sayfası durmaz; acil durdurma sıraya girmeden kendi bağlantısını açar.
- **E-STOP'tan kasıtlı çıkış:** `POST /arduino/estop/clear` (Pi API) → `estop_clear` (anahtar gerekir).
- **ESP olayları HTTP'de:** ESP son 16 olayı (`estop`, güç/sigorta, RFID, stall, aşırı sıcaklık…) halka tamponda tutar; `GET /events?since=<seq>` yeni olanları döner. Pi `0.5 s`'de bir yoklar ve seri yoldaki olay işleyicilerine verir (ilk yoklamada geçmişi tekrar oynatmaz; arada kayıp olursa uyarı loglar). Eğim/devrilme (`cliff`) algısı seri telemetri açık olmasa da her IMU okumasında çalışır ve motorlar etkinse E-STOP (`tilt`) verir.
