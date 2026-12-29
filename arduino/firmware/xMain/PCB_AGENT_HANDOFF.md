# SentryBOT PCB ve Elektronik Sistem Devir Dosyası (ESP32-S3 N16R8 Tek Kart Mimarisi)

Bu belge, SentryBOT robotunun tek kontrolcü karta geçişi için PCB, güç dağıtımı, çift Type-C USB arayüzü, seviye dönüşümü, kablo demeti, konektör, RF/EMI uyumluluk, güvenlik, üretim ve bring-up çalışmalarını yürütecek PCB tasarımcısı için hazırlanmıştır.

Önceki çift kart (`Arduino Mega 2560 + harici ESP32 köprüsü`) mimarisi **tamamen kaldırılmıştır**. Tüm robot hareketi, sensör tarama, Wi-Fi/HTTP API, modern Web arayüzü ve dahili durum LED'i doğrudan tek bir **ESP32-S3-WROOM-1 N16R8 (16 MB Flash, 8 MB Octal PSRAM, Dual Type-C)** kontrolcüsü üzerinde çalışır.

Bilgiler üç sınıfta sunulur: **Kesin Firmware Yapılandırması** (`xConfig.h` ve kaynak koddan birebir), **Donanım Tasarım Kuralı** ve **Üretim Öncesi Doğrulanması Gereken Açık Karar**. Kaynak kodda tanımlı olmayan gerçek batarya gerilimi, motor faz/stall akımları, mekanik ölçüler ve konektör mekaniği varsayılmamalıdır.

---

## 0. Devir Özeti (Tek Kart ESP32-S3 N16R8)

- **Tek Ana Kontrolcü:** `ESP32-S3-WROOM-1-N16R8` (240 MHz dual-core, 16 MB Flash, 8 MB Octal PSRAM, **3.3 V lojik**). Arduino Mega 2560 ve harici UART bridge yoktur.
- **Çift Type-C Soket:** Modülde/kartta **2 adet USB Type-C soketi** bulunur (flashlama, seri debug log ve opsiyonel kablolu CLI testi için); üretim bağlantısı **Wi-Fi HTTP (`esp_http`, port 8080/80, mDNS `sentrybot-2.local`)** üzerinden çalışır.
- **Dahili Durum NeoPixel (`GPIO 48`):** Kart üzerindeki adreslenebilir WS2812 RGB LED (`GPIO 48`) robotun her çalışma ve hata durumunu (`booting`, `wifi_connecting`, `standby`, `ready`, `head_track`, `skate_drive`, `calibrating`, `obstacle_avoid`, `stall_fault`, `estop_hb_timeout`, `estop`, `overheat`, `led_test`) canlı renk/animasyonla gösterir.
- **İki Servo (Doğrudan ESP32-S3 GPIO PWM — Varsayılan; Opsiyonel PCA9685 Yedeği):** Varsayılan (`SERVO_USE_PCA9685=0`, `EBYTE_ENABLED=0`) modda **Pan (`GPIO 42`)** ve **Tilt (`GPIO 47`)** doğrudan ESP32-S3 yerleşik `LEDC` 14-bit donanım PWM kanalları (`ch 2/3`, `50 Hz`, `500–2500 us`, Buzzer `ch 0/1`'den ayrık timer) ile sürülür; kullanılmayan kulak kanalları (`PIN_PI_SERVO_1/2 = -1`) yazılımda sanal/devre dışı tutulur. Yedek `PCA9685 (0x40)` desteği yalnızca `-DSERVO_USE_PCA9685=1` ile etkinleştirilir (`CH14/15/7/8`). Servo sinyali `3.3 V`, servo gücü ise ayrı harici `5 V BEC + ortak GND` olmalıdır.
- **İki Stepper Motor:** `GPIO 15/16` (Motor 1 STEP/DIR), `GPIO 17/18` (Motor 2 STEP/DIR) ve ortak aktif-LOW `GPIO 21 (ENABLE)`.
- **İki Hall Enkoder (`GPIO 4`, `GPIO 5`):** JP_H0/1 `1-2` = analog (varsayılan, firmware `HALL_ANALOG_MODE 1`: `esp_timer` ile sabit hızlı 12-bit ADC1 örnekleme, açılış medyan tabanı ± histerezis eşikleri, iki kutup); `2-3` = dijital (LM393 DO, `RISING` kesmesi + yazılım debounce, `HALL_ANALOG_MODE 0`). Kapalı çevrim hız PID'i için kullanılır.
- **MPU6050 IMU (`0x68`/`0x69`) ve 20x4 I2C LCD (`0x3F` + otomatik tarama):** Aynı I2C (`GPIO 8/9`) üzerindedir. Otomatik tarama Güç Kartı'ndaki `PCF8574P` adresini (`PDB_PCF8574_ADDR = 0x20`, `xConfig.h`) **asla denemez**: o entegre 12 V motor, Pi 5.1 V ve Pi watchdog hatlarını anahtarlar. 20x4 LCD `5 V` modülse LCD koluna `3.3 V <-> 5 V` I2C seviye çevirici konmalıdır.
- **MFRC522 RFID (`SPI` / FSPI):** `GPIO 12 (SCK)`, `GPIO 13 (MISO)`, `GPIO 11 (MOSI)`, `GPIO 10 (SS)`, `GPIO 14 (RST)` — artık ESP32-S3 ile **doğal `3.3 V` uyumludur**.
- **Non-blocking HC-SR04 (`GPIO 6 TRIG`, `GPIO 7 ECHO`):** Hardware interrupt yakalamalı (`pulseIn` bloklaması yok). Sensör `5 V` ise `ECHO` hattında `5 V -> 3.3 V` seviye dönüşümü **zorunludur**.
- **Aktif Yan Çevre Birimleri:** Çift Lazer (`GPIO 1/2`), Çift Buzzer LEDC PWM (`GPIO 39/40`), DS18B20 1-Wire 8 sensör (`GPIO 41`, `4.7 kΩ` `3.3 V` pull-up).
- **Güvenlik:** Heartbeat `4500 ms` içinde gelmezse (`g_linkEverAlive` sonrası) firmware kilitlenen E-STOP uygular. PCB donanımsal E-STOP ve `GPIO 21` `ENABLE` pull-up + lazer pull-down güvenli başlangıç dirençlerini taşımak zorundadır.

---

## 1. Kaynak ve Güven Seviyesi

| Kaynak | Kapsam | Güven Seviyesi |
| --- | --- | --- |
| `xConfig.h` | Pinout (`GPIO 1..48`), I2C/SPI adresleri, limitler, PID/güvenlik sabitleri | Kesin firmware yapılandırması |
| `xMain.ino` | Dual-core FreeRTOS başlatma sırası (`Core 0` Web / `Core 1` Motion), WDT, güvenlik | Kesin çalışma davranışı |
| `xRobot.h`, `xServoBus.h`, `xStepperPair.h` | Servo easing, stepper PID/rampa, IMU skate PID (`Kp/Ki/Kd`), stall, enable | Kesin çalışma davranışı |
| `peripherals/xStatusLed.h` | `GPIO 48` dahili NeoPixel durum öncelik matrisi ve renk kodları (`Adafruit_NeoPixel`) | Kesin çalışma davranışı |
| `net/xWebServer.h`, `web/cockpit.html` (`index.h` ondan üretilir) | Wi-Fi STA/AP, mDNS, `/send`, `/request`, `/state`, `/healthz`, `/led`, `/panel`, `/log`, `/update`, web kokpiti | Kesin protokol & arayüz davranışı |
| `xNvsStorage.h` | NVS Preferences kalıcı kayıtları (IMU offset, Buzzer, Hall PPR, Stepper PID) | Kesin çalışma davranışı |
| Mekanik çizimler / Motor-Batarya datasheet | Gövde ölçüleri, kablo uzunluğu, akım, voltaj, konektör serisi | Bu devir kapsamında yok (Açık karar) |

---

## 2. Çift Type-C ve ESP32-S3 N16R8 Yasaklı Pin Kuralları

### 2.1 Çift Type-C USB Mimarisi
1. **Type-C #1 (Native USB OTG):** `GPIO 19 (USB D-)` ve `GPIO 20 (USB D+)` doğrudan MCU USB PHY pinlerine gider. Hat üzerinde düşük kapasitanslı ESD koruması (`USBLC6-2SC6` vb.) ve **seri `22 Ω` empedans direnci** (gerekliyse datasheet'e göre) değerlendirilmelidir.
2. **Type-C #2 (USB-UART0 Bridge):** Dahili/on-board USB-UART köprü çipi (CP2102/CH343 vb.) üzerinden `GPIO 43 (U0TXD)` ve `GPIO 44 (U0RXD)` hatlarına bağlanır; klasik `DTR/RTS` transistor auto-reset devresi (`GPIO 0` ve `EN`) korunmalıdır.
3. **VBUS Güç İzolasyonu (KRİTİK):** İki Type-C portu ve ana bataryanın `AUX_5V` rayı aynı anda takılırsa **geri besleme (back-power)** olmaması için her Type-C VBUS girişinde Schottky diyot / ideal diyot (`ORing`) koruması bulunmalıdır. Bilgisayar USB portu motor (`VMOT`) veya servo (`SERVO_V+`) raylarını **asla** besleyememelidir!

### 2.2 ESP32-S3-N16R8 Yasaklı / Kullanılmaması Gereken Pinler

| GPIO Aralığı / Pini | Dahili İşlevi | PCB Kuralı |
| --- | --- | --- |
| `GPIO 26 – 32` | Dahili SPI Flash | **KESİNLİKLE BOŞ BIRAKILACAK** |
| `GPIO 33 – 37` | Dahili Octal PSRAM (N16R8 8 MB) | **KESİNLİKLE BOŞ BIRAKILACAK** (Dış devre bağlanırsa modül boot etmez/çöker!) |
| `GPIO 19, 20` | Type-C #1 Native USB D-/D+ | Sadece Type-C #1 USB hattına ait |
| `GPIO 43, 44` | Type-C #2 UART0 TX/RX | Sadece Type-C #2 USB-UART / debug |
| `GPIO 0` | BOOT Strapping + BOOT butonu | Açılışta harici devre HIGH çekmeyi bozmamalı |
| `GPIO 3, 45, 46` | Strapping pinleri (JTAG / VDD_SPI) | Harici aktif çıkış veya pull yükü bağlanmaz |
| `CHIP_PU (EN)` | Reset / Enable | `10 kΩ -> 3.3V` + `1 uF -> GND` RC reset devresi zorunlu |

---

## 3. Tam ESP32-S3-N16R8 GPIO Tahsis Tablosu

Tüm aktif sinyaller yalnızca güvenli boş GPIO'lara atanmıştır (`xConfig.h` ile %100 birebir):

| GPIO | Sinyal Adı | Durum | Yön | Lojik | PCB / Elektriksel Not |
| --- | --- | --- | --- | --- | --- |
| **GPIO 1** | `LASER1_CTRL` | Aktif | Çıkış | 3.3V | MOSFET/NPN sürücü + 10k pull-down (**Default OFF**) |
| **GPIO 2** | `LASER2_CTRL` | Aktif | Çıkış | 3.3V | MOSFET/NPN sürücü + 10k pull-down (**Default OFF**) |
| **GPIO 4** | `HALL0` | Aktif | Giriş | 3.3V | Interrupt + ADC1_CH3; RC filtre + 3.3V seviye güvenli |
| **GPIO 5** | `HALL1` | Aktif | Giriş | 3.3V | Interrupt + ADC1_CH4; RC filtre + 3.3V seviye güvenli |
| **GPIO 6** | `ULTRA_TRIG` | Aktif | Çıkış | 3.3V | HC-SR04 TRIG (`LOW` boşta) |
| **GPIO 7** | `ULTRA_ECHO` | Aktif | Giriş | **3.3V Max!** | `5V` HC-SR04 kullanılırsa **bölücü/shifter ZORUNLU** |
| **GPIO 8** | `I2C_SDA` | Aktif | Çift yönlü | 3.3V | MPU6050 (`0x68/69`), 5V LCD (shifter), opsiyonel PCA9685 (`0x40`) |
| **GPIO 9** | `I2C_SCL` | Aktif | Çift yönlü | 3.3V | Ortak bus; toplam eşdeğer pull-up `~2.2k–4.7k` |
| **GPIO 10** | `RFID_SS` | Aktif | Çıkış | 3.3V | FSPI `CS0`, 10k pull-up önerilir |
| **GPIO 11** | `SPI_MOSI` | Aktif | Çıkış | 3.3V | FSPI `FSPID` |
| **GPIO 12** | `SPI_SCK` | Aktif | Çıkış | 3.3V | FSPI `FSPICLK` (kısa iz) |
| **GPIO 13** | `SPI_MISO` | Aktif | Giriş | 3.3V | FSPI `FSPIQ` |
| **GPIO 14** | `RFID_RST` | Aktif | Çıkış | 3.3V | MFRC522 donanım reset |
| **GPIO 15** | `STEPPER1_STEP` | Aktif | Çıkış | 3.3V | Motor 1 STEP darbesi |
| **GPIO 16** | `STEPPER1_DIR` | Aktif | Çıkış | 3.3V | Motor 1 yön |
| **GPIO 17** | `STEPPER2_STEP` | Aktif | Çıkış | 3.3V | Motor 2 STEP darbesi |
| **GPIO 18** | `STEPPER2_DIR` | Aktif | Çıkış | 3.3V | Motor 2 yön |
| **GPIO 21** | `STEPPER_ENABLE` | Aktif | Çıkış | 3.3V | Ortak aktif-LOW; **10k -> 3.3V pull-up (boot'ta DISABLE!)** |
| **GPIO 38** | `IR_PIN` (`RADIO_IRQ` ops.) | **IR Aktif** | Giriş | 3.3V | `IR_HW_ENABLED=1` fiziksel IR alıcı (varsayılan), `EBYTE_ENABLED=0` |
| **GPIO 39** | `BUZZER_LOUD` | Aktif | Çıkış | 3.3V | LEDC PWM -> NPN/MOSFET sürücü (default LOW) |
| **GPIO 40** | `BUZZER_QUIET` | Aktif | Çıkış | 3.3V | LEDC PWM -> NPN/MOSFET sürücü (default LOW) |
| **GPIO 41** | `DS18_DATA` | Aktif | Çift yönlü | 3.3V | 1-Wire 8 sensör; **4.7 kΩ -> 3.3V pull-up** + TVS |
| **GPIO 42** | `PAN_SERVO_PWM` | **Pan Aktif** | Çıkış | 3.3V PWM | Doğrudan Pan Servo (`50 Hz LEDC ch2`, `EBYTE_ENABLED=0`) |
| **GPIO 47** | `TILT_SERVO_PWM` | **Tilt Aktif** | Çıkış | 3.3V PWM | Doğrudan Tilt Servo (`50 Hz LEDC ch3`, `EBYTE_ENABLED=0`) |
| **GPIO 48** | `STATUS_NEOPIXEL` | Aktif | Çıkış | 3.3V | Dahili WS2812B durum LED'i (`NEO_GRB`, **kasa ışık borusu önerilir**) |

---

## 4. 3.3 V ↔ 5 V Seviye Uyumu ve Çevre Birimi Kuralları

ESP32-S3 tüm GPIO'larda **maksimum `3.6 V` (`3.3 V` nominal)** toleranslıdır; `5 V` uyumlu (5V-tolerant) değildir.

| Alt Sistem | Besleme | Haberleşme / Lojik | PCB Çözümü |
| --- | --- | --- | --- |
| **MPU6050 IMU** (`0x68`/`0x69`) | `3.3 V` (`SENSOR_3V3`) | I2C `3.3 V` | Doğrudan bağlanır; yakınında `100 nF` + `10 uF` bypass, gövde merkezinde titreşimsiz montaj |
| **Pan / Tilt Servolar** (Varsayılan Doğrudan GPIO; Ops. `PCA9685`) | `SERVO_V+ = 5 V BEC` | PWM `3.3 V` (`GPIO 42/47`) | PWM sinyal telleri doğrudan `GPIO 42/47` (`220–330 Ω` seri koruma direnci önerilir); `5 V` güç yalnızca harici BEC üzerinden verilir, `GND` ESP32 ile ortaklanır |
| **20x4 I2C LCD** (`0x3F` vb.) | `5 V` (`AUX_5V`) | I2C `5 V` backpack | LCD tarafındaki `5 V` pull-up ESP32-S3'ü zorlamaması için LCD koluna **çift yönlü BSS138 `3.3 V <-> 5 V` level shifter** konmalıdır |
| **MFRC522 RFID** | `3.3 V` (`SENSOR_3V3`) | SPI `3.3 V` | Doğrudan bağlanır (Mega 5V seviye sorunu ortadan kalktı!). Anten altı/çevresinde bakır keep-out zorunlu |
| **Stepper Sürücüler** | `VMOT` (Motor), `VDD = 3.3 V` | `3.3 V` STEP/DIR/EN | Sürücünün (örn. `TMC2209`/`DRV8825`/`A4988` `3.3V VDD`) `3.3 V` lojik eşiği doğrulanmalıdır. `ENABLE` (`GPIO 21`) mutlaka pull-up ile pasif başlar |
| **HC-SR04 Ultrasonik** | `5 V` (veya `3.3 V` P tipi) | `TRIG 3.3V`, `ECHO -> 3.3V` | `5 V` HC-SR04 kullanılırsa `ECHO` çıkışına `10 kΩ / 20 kΩ` gerilim bölücü (+ opsiyonel Schottky clamp) **ZORUNLU** |
| **Hall Sensörler** (`0/1`) | `3.3 V` veya `5 V` sensöre göre | Çıkış `3.3 V` clamp/PU | Open-collector ise `3.3 V`'a `10 kΩ` pull-up; `5 V` push-pull ise seviye bölücü |
| **Lazerler (`1/2`) & Buzzerlar** | `AUX_5V` (veya modül voltajı) | MOSFET/NPN düşük taraf/yüksek taraf | ESP32 GPIO akımı `<= 12 mA` tutulmalı; gate/base pull-down ile reset anında **%100 OFF** |
| **DS18B20 (8 adet)** | `3.3 V` (`SENSOR_3V3`) | 1-Wire (`GPIO 41`) | Parazit güç **kullanılmaz** (`3.3V`, `GND`, `DATA`); `4.7 kΩ -> 3.3V` pull-up |

### Servo Pin Haritası (Varsayılan Doğrudan GPIO PWM — `SERVO_USE_PCA9685=0`)
- `GPIO 42` (Index 0): Head Pan (`30°–150°`)
- `GPIO 47` (Index 1): Head Tilt (`60°–120°`)
- `-1` (Index 2 / Ear Servo 1): Sanal / Bağlı değil
- `-1` (Index 3 / Ear Servo 2): Sanal / Bağlı değil
- PWM: `50 Hz LEDC (14-bit)`, `500–2500 us`. Opsiyonel `PCA9685 (0x40)` moduna dönülecekse `-DSERVO_USE_PCA9685=1` (`CH14/CH15/CH7/CH8`) kullanılır. Servolar asla ESP32 `3.3 V` pininden beslenmez; harici `5 V BEC` + ortak `GND` zorunludur.

---

## 5. Güç Mimarisi ve Topraklama (5 Ray)

Gerçek batarya gerilimi (`LiPo` / `LiFePO4` / adaptör) ve motor/servo tepe akımları bomba seçimi öncesi ölçülmeli; regülatör ve sigortalar buna göre boyutlandırılmalıdır:

| Güç Rayı | Beslediği Katman | Regülatör / Koruma Gereksinimi | Topraklama (GND) Kuralı |
| --- | --- | --- | --- |
| `BAT_RAW` | Ana giriş | Ana sigorta + ters polarite MOSFET + TVS | Tek yıldız referans noktası |
| `MOTOR_VMOT` | Stepper `VMOT` | Doğrudan batarya / buck; her sürücü yakınında `>=100 uF` düşük ESR bulk + TVS | Yüksek `di/dt` motor dönüşü MCU/IMU altından **geçirilmez** |
| `SERVO_V+` | 2x Servo (`Pan + Tilt`) | Yüksek tepe akımlı ayrı harici `5 V` DC/DC BEC (`470–1000 uF` bulk) | Servo güç dönüşü ESP32 GND ile yıldız ortaklanır |
| `AUX_5V` | LCD arka ışık, lazer, 5V HC-SR04, buzzer | Temiz buck (`>=2 A`) + Type-C VBUS ORing izolasyonu | Dijital dönüşle kontrollü birleşim |
| `ESP_3V3` | **ESP32-S3-N16R8**, IMU, RFID, Hall, DS18B20 | Wi-Fi TX tepe akımı (`~500 mA` burst) + sensörler için **`>= 1.0–1.5 A`** düşük gürültülü regülatör (`22 uF + 100 nF` ESP32 pin dibinde) | Sürekli analog/dijital referans düzlemi (`GND plane`) |

---

## 6. RF (Wi-Fi) Anten, EMI, Bölgeleme ve Koruma

1. **ESP32-S3 Anten Keep-Out:** `ESP32-S3-WROOM-1` modülünün PCB anten ucu kart kenarından taşmalı veya üretici datasheet ölçüsünce tüm bakır katmanlarda (**Top/Bottom/Inner**) `GND` ve iz **tam keep-out** bırakılmalıdır (U.FL/IPEX versiyonsa harici anten konnektörü).
2. **PCB Bölgeleme:**
   - Bölge A: **RF + ESP32-S3 MCU + Çift Type-C + GPIO 48 Status LED** (kart kenarında dışarı görünür & USB erişilebilir).
   - Bölge B: **I2C / SPI Sensör Hattı** (`GPIO 8/9` I2C, `GPIO 10..14` SPI, MPU6050 gövde merkezinde).
   - Bölge C: **Stepper & Motor Power** (`MOTOR_VMOT` kalın bakır + termal pad; STEP/DIR `GPIO 15..18` motor fazlarından ayrı).
   - Bölge D: **Servo V+ & Aktüatör Çıkışları** (`GPIO 42/47` Pan/Tilt çıkışları + bulk kondansatör + MOSFET lazer/buzzer sürücüleri).
   - Bölge E: **Fiziksel Güvenlik** (E-STOP kilitli buton konektörü + ana güç anahtarı + sigorta).
3. **ESD / TVS Koruması:**
   - İki Type-C USB veri/VBUS hattında düşük kapasitanslı USB ESD koruma.
   - Uzun kablo demeti giden harici konektörler (`HC-SR04`, `Hall 0/1`, `DS18B20`, `LCD`) için seri `22–100 Ω` koruma direnci + `ESD` diyot opsiyonu.

---

## 7. Firmware Davranışı, Durum LED'i (GPIO 48) ve Protokol Karşılığı

### 7.1 Dual-Core FreeRTOS Çalışması & Güvenlik
- **Core 0:** Wi-Fi (`WIFI_STA` + opsiyonel SoftAP `SentryBOT-S3` fallback), mDNS (`sentrybot-2.local`), HTTP Web Server (`8080` & `80`) ve web kokpiti (`web/cockpit.html`).
- **Core 1:** Sabit gerçek zamanlı kontrol görevi (`Sensors`, `StepperPair`, `ServoBus`, `Imu` 50 Hz, `IrMenu`, `Buzzer`, `esp_task_wdt` 3 sn watchdog). Motor adımlaması Wi-Fi trafiğinden etkilenmez.
- **Heartbeat & Kilitlenen E-STOP:** Pi veya Web Keepalive ilk `"hb"` gönderdiğinde aktif watchdog devralır; `4500 ms` boyunca yeni `"hb"` gelmezse (`hb_timeout`) servolar bırakılır (`full off`), steppers + PID durdurulur, `ENABLE` kesilir, lazerler kapatılır ve `estop_clear` gelene kadar kilitli kalır. Web Keepalive arayüzden elle kapatıldığında `hb_stop` gönderir.
- **Non-blocking Sensörler:** HC-SR04 `ECHO` (`GPIO 7`) hardware interrupt ile, Hall enkoderler (`GPIO 4/5`) analog modda `esp_timer` örneklemesiyle (dijital modda interrupt) ölçülür; DS18B20 asenkron okunur (`750 ms` dönüşüm döngüyü kilitlemez).
- **NVS Flash Kalibrasyon (`Preferences` `"sentrybot"`):** IMU pitch/roll offsetleri, Buzzer frekansları, Hall PPR (uint16), Stepper PID kazançları (`Kp/Ki/Kd`) wear-leveled NVS bellekte saklanır (harici EEPROM gerektirmez).

### 7.2 Onboard NeoPixel Durum Göstergesi (`GPIO 48`)
Kasa tasarımında kullanıcı `GPIO 48` LED'ini görebilmelidir (pencere / ışık borusu / şeffaf difüzör):

| Öncelik | Durum Kodu | Renk / Desen | Anlamı |
| --- | --- | --- | --- |
| 1 | `overheat` | Kırmızı-Turuncu hızlı flaş | `DS18B20 >= 60 °C` aşırı ısınma alarmı |
| 2 | `estop_hb_timeout` | Kırmızı çift flaş + duraklama | Heartbeat linki koptu, E-STOP kilitli |
| 3 | `estop` | Parlak Kırmızı nefes / sabit | Manuel / komut E-STOP aktif |
| 4 | `stall_fault` | Turuncu ↔ Magenta değişimli | Stepper / Hall teker sıkışması (`stall`) |
| 5 | `obstacle_avoid` | Sarı hızlı flaş | Ultrasonik `< 25 cm` engel kaçınma aktif |
| 6 | `calibrating` | Cyan ↔ Mor hızlı nabız | Hall / IMU kalibrasyonu sürüyor |
| 7 | `booting` | Beyaz-Mavi dalga | Açılış / donanım taraması |
| 8 | `wifi_connecting` | Mavi hızlı flaş | Wi-Fi STA bağlanıyor / AP hazırlanıyor |
| 9 | `skate_drive` | Canlı Zümrüt Yeşili nabız | Motorlar sürüş / skate modunda |
| 10 | `head_track` | Turkuaz / Mint parıltı | Kafa takibi / aktif servo hareketi |
| 11 | `ready` | Sakin Cyan yavaş nefes | Sistem kurulu (`armed`), link sağlıklı |
| 12 | `standby` | Kısık Kehribar (Amber) nefes | Açıldı, komut/heartbeat bekleniyor (stepper coil OFF) |

---

## 8. Konektör Standardı

| Konektör | Sinyaller | Pin | Alan | Not |
| --- | --- | --- | --- | --- |
| Stepper 1 Logic | `STEP1(15), DIR1(16), EN(21), GND` | 4 | Sinyal 3.3V | Polarize |
| Stepper 2 Logic | `STEP2(17), DIR2(18), EN(21), GND` | 4 | Sinyal 3.3V | Polarize |
| Motor 1 / 2 Güç | `A+, A-, B+, B-` | 4x2 | Yüksek akım | Kilitli kalın tip |
| Servo Çıkışı (`Pan/Tilt`) | `SERVO_5V+, GND, PAN(42), TILT(47)` | 2x3 | Servo güç+PWM | Harici `5V` BEC; ESP32 3V3 kullanılmaz |
| IMU (`MPU6050`) | `3V3, GND, SDA(8), SCL(9)` | 4 | I2C 3.3V | Kısa yol / kart üstü |
| 20x4 LCD | `5V, GND, SDA_5V, SCL_5V` | 4 | I2C 5V | Shifter sonrası çıkış |
| RFID (`MFRC522`) | `3V3, GND, SS(10), RST(14), MOSI(11), MISO(13), SCK(12)` | 7 | SPI 3.3V | Kilitli, kısa |
| Ultrasonik (`HC-SR04`) | `5V/3V3, GND, TRIG(6), ECHO(7)` | 4 | Sensör | `ECHO` 3.3V korumalı |
| Hall `0` & `1` | `3V3, GND, SIG(4/5)` | 3x2 | Sensör | Kilitli |
| DS18B20 Bus | `3V3, GND, DATA(41)` | 3 | 1-Wire | `4.7kΩ` kartta pull-up |
| Laser `1` & `2` | `V+, GND` (MOSFET anahtarlı) | 2x2 | Aktüatör | Pin1/polarite işaretli |
| Buzzers `Loud/Quiet` | `BZ+, BZ-` (transistor sürücülü) | 2x2 | Ses | Polarize |
| Fiziksel E-STOP | Kilitli kesme / EN kesici | 2–4 | Güvenlik | Dışarıdan erişilebilir |

---

## 9. Bring-Up (Kart Ayağa Kaldırma) Fazları

| Faz | Kontrol Kapsamı | Kritik Ölçüm / Kabul Kriteri |
| --- | --- | --- |
| **0. Enerjisiz Görsel** | Kısa devre, polarite, N16R8 yasak pin kontrolü | `3V3/5V/VMOT/SERVO_V+` arası kısa devre yok; `GPIO 26–37` boşta |
| **1. Güç & Çift Type-C** | Type-C #1 (`19/20`), Type-C #2 (`43/44`), `ESP_3V3`, `AUX_5V` | Type-C takılıyken `VMOT/SERVO_V+` geri beslenmez; `ESP_3V3` `3.3V ±3%`; `GPIO 48` LED açılışta yanar |
| **2. Boot & Strapping** | Flash, 8 MB Octal PSRAM tanıma, WDT, Wi-Fi | Seri konsolda `"board":"esp32s3-n16r8"`, `8 MB PSRAM` görülür; `mtr` yükünde brownout reset olmaz |
| **3. I2C & Seviye Çevirici** | `MPU6050 (0x68/69)`, `LCD (0x3F/27)` (ops. PCA9685 `0x40`) | Cihazlar birlikte ACK; LCD sökülse bile IMU timeout oluşmaz (`i2c_errors == 0`) |
| **4. Servo & Güç Geçici (Transient)** | `GPIO 42 (Pan)` / `GPIO 47 (Tilt)` eşzamanlı hareket | `SERVO_V+` düşüşü `ESP_3V3`'ü düşürmez; E-STOP PWM pinlerini `detach()` eder |
| **5. Stepper & Enable Güvenliği** | `GPIO 15..18`, `EN GPIO 21`, akım sınırı | Reset ve boot'ta motor milleri serbest (pull-up EN HIGH); düşük hızda ters yön/ısı yok |
| **6. Hall & PID & Stall** | `GPIO 4/5` interrupt darbe kalitesi, stall | Motor dönerken temiz darbe; kablo çıkarınca `1000 ms` içinde `stall` ve `EN` pasif |
| **7. RFID, Ultra, DS18, Lazer, Buzzer** | SPI, Echo 3.3V clamp, 8x sıcaklık, MOSFET | `ECHO` tepesi `<= 3.3V`; lazerler reset/boot'ta %100 sönük; MOSFET ısınmıyor |
| **8. Güvenlik & Kablosuz Saha / EMI** | Wi-Fi HTTP `/healthz`, `/state`, E-STOP, tam yük EMI | Tam motor yükünde Wi-Fi RSSI / I2C `i2c_errors` bozulmaz; fiziksel + yazılımsal E-STOP keser |

---

## 10. Açık Karar Kayıtları & BOM Eksikleri (PCB Ajanı Kapatacak)

Üretime / Gerber çıkışına geçmeden şu kalemler gerçek parça datasheet'i ve ölçümle karara bağlanmalıdır:
1. **Ana Batarya Nominal/Tepe Gerilimi & Kapasitesi:** `BAT_RAW` TVS, ters polarite MOSFET ve sigorta hesabı için netleştirilmeli.
2. **Stepper Sürücü Modeli & Faz Akımı:** (`TMC2209` / `DRV8825` / harici sürücü?) `3.3 V` lojik eşiği, `MS` mikrostep jumper'ları (`xConfig.h MICROSTEP` ile eşleşecek!) ve termal bakır alanı kesinleştirilmeli.
3. **Servo Model & Stall Akımı:** 2 servonun (Pan/Tilt) aynı anda kilitlenmesi (`stall`) durumu için harici `5 V BEC` tepe akım kapasitesi seçilmeli.
4. **Fiziksel E-STOP Topolojisi:** Kilitli E-STOP anahtarı doğrudan `MOTOR_VMOT`/`SERVO_V+` gücünü mü kesecek yoksa hem gücü hem `STEPPER_ENABLE` (`GPIO 21`) hattını mı?
5. **Ultrasonik Sensör Tipi:** `3.3 V` (`HC-SR04P`/`RCWL-1601`) mi yoksa `5 V` (`HC-SR04` + gerilim bölücü) mi?
6. **Hall Sensör Çıkış Tipi:** Open-collector ise `10 kΩ -> 3.3 V` pull-up şemaya kesin eklenmeli.
7. **20x4 LCD Kablo Uzunluğu & I2C Pull-Up:** Şema üzerindeki toplam paralel pull-up direnci ve BSS138 level-shifter bölümü doğrulanmalı.
8. **Lazer Modül Akımı & Göz Güvenliği:** Lazer modüllerin çektiği akım ve MOSFET sürücü / fiziksel kesme ihtiyacı netleştirilmeli.
9. **ESP32-S3 Anten Tipi & Kutu İçi Durum LED'i Görünürlüğü:** PCB anten mi IPEX harici anten mi? Kasa üzerinde `GPIO 48` için ışık borusu / şeffaf pencere konumu belirlenecek.

---

## 11. Teslim Paketi Kontrol Listesi

- [x] `%0 SMD` (Tam THT / Kalem Havya + Tak-Çıkar Modül) Şematik & PCB kaynak dosyaları (`SentryBOT_S3_Mainboard_YD_N16R8_Rev6`, `SentryBOT_Body_PowerPDB_Rev2`, `SoundBoard_RPi5_RevD`)
- [x] TR tedarikli BOM listeleri (`BOM_Ana_Kart_Rev6.csv`, `BOM_Guc_Karti_Rev2.csv`, `BOM_Kafa_Karti_RevD.csv` — `Direnc.net` birincil, ses modülleri `Robotistan`)
- [x] Pinout tabloları (`circuit/Ana Kart/S3_GPIO_MAP.csv`, `EXTERNAL_HEADERS.csv`)
- [x] DRC (`0`), ERC (`0`), bağlantı (`0`) ve parite (`0`) raporları + 3D önizlemeler
- [ ] Gerber / Drill üretimi (üretici seçimi sonrası son kontrolle çıkarılacak)
- [ ] Fiziksel kart üstü Bring-up Faz 0–8 test kayıtları

### Rev. 6 / PDB Rev. 2 / Kafa RevD (`%0 SMD`) Güncellemesi (6 Aralık 2026)
- **Tamamen Delik İçi (`%0 SMD` / `0` SMD Pad) & Tam Simetri:** Üç karttaki tüm `0805`, `SOT-23`, `SOIC-8`, `SMAJ/SMBJ/SMCJ` SMD parçalar kaldırıldı; yerlerine kalem havya dostu `1/4W Axial` dirençler, `C_Disc` seramikler, `LD1117V33 (TO-220)`, `BC337 (TO-92)`, `1N5822 (DO-201AD)`, `BAT85 (DO-35)`, `1N4148 (DO-41)` ve **`1.5KE24A / P6KE16A / P6KE6V8A`** THT TVS diyotlar konuldu; tüm kartlar `X` merkez eksenine göre simetrikleştirildi ve alt klemensler PDB Rev2–Ana Kart Rev6 arasında hizalandı.
- **Merkezi Güç Koruması & `10–24 V` Geniş Giriş (PDB Rev. 2):** Tüm sigortalar (`F_MAIN 15A`, `F_PI/HEAD/BODY5 5A`, `F_12V 8A`), `IRF4905 + 12V 1W Zener` ters polarite koruması ve TVS bastırma **Güç Kartı PDB Rev. 2** üzerinde merkezileştirildi; Ana Kart Rev. 6 ve Kafa Kartı RevD üzerindeki mükerrer sigorta/TVS'ler temizlendi. `XL4016/XL4015` modülleri ve `IRF4905` sürmesi sayesinde kart `10–24 V` arasında (`19.5 V` adaptör, `12 V` PSU veya `3S–5S` Li-ion batarya) sorunsuz çalışır; `12 V` / `3S` kullanımında `MOD_12V` sökülüp `J_12V_BYP` vidalı köprüsü kapatılarak sıfır düşümlü doğrudan `12 V` beslemesi sağlanabilir (veya `MOD_12V` pedlerine 4 kablolu Buck-Boost bağlanır). PDB Rev. 2 ve Ana Kart Rev. 6 `X=60.0 mm` merkezine tam ayna simetriktir (`MPU6050` ve `4-ch LLC` `3B WRL` modeliyle merkez omurgada `ESP -> açık USB-C -> MPU6050 -> LLC` sırasında hizalandı; USB-C önünde pini/header'ı bulunmayan temiz geçiş açıldı, üç karttaki tüm direnç/kondansatör/diyot/transistör/modül bileşenleri `0.80 mm` ipek baskı isim+değer etiketiyle işaretlendi ve alt klemensler `14.96..99.96` / merkezler `17.50..102.50` birebir hizalandı).
- **Tak-Çıkar Modüller, Strapping Güvenliği & Dişi Headerlar:** Ana Kartta çift simetrik `DRV1/2` (`12.70 mm` gerçek pin-row aralıklı `2× 1×8` A4988/DRV8825/TMC2209 dişi soket; `DRV3` ve `J_STEP4_EXP` kaldırılarak `GPIO 3/45/46` strapping pinleri boşaltıldı), `MOD_I2C_LVL` (`10.16 mm` gerçek aralıklı `2× 1×6` 4-ch BSS138 I²C seviye çevirici soketi), `J_ESP_L/R` (`2× 1×22` `25.40 mm`), `J_MPU` (`1×8` yatay), `J_RFID` (`1×8` gerçek RC522 sırası), `J_HALL0/1` (`1×3` dişi — hazır 3.3 V Arduino Hall modülü), `J_LASER1/2` (`1×2` dişi — 2-pin X-cross lazer) ve `J_BZ1/2` (`2× 1×1` dişi — 2-pin pasif `GPIO 39` LEDC + aktif `GPIO 40` DC + `4.7k` boot PD); Kafa Kartı RevD'de `2× MAX98357A (1×7)` + `2× SPH0645 (1×6)` soketleri ve USB-C masaüstü testi için `JP_PI_PWR` (`JP_PI (USB=AÇ)`) geri besleme koruma jumper'ı kullanıldı.
- **Doğrulama:** Üç kartta da KiCad 10 CLI ile **`ERC=0 | DRC=0 | Unconnected=0 | Parity=0`** elde edildi.
