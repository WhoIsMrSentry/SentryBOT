# Runtime Console (`modules/runtime_console`)

SentryBOT V5 çalışma zamanı kontrol merkezi, canlı SSE telemetri köprüsü, terminal panelleri ve merkezi loglama katmanıdır.

## Web Operasyon Konsolu (`/console`)

- **Arayüz Adresi:** `http://localhost:8080/console` veya aynı ağdaki cihazlardan `http://<pi-ip>:8080/console`
- **Anahtar:** robotun çalıştığı bilgisayarda `localhost` adresiyle açınca gerekmez. Telefondan ya da başka bir bilgisayardan açınca sayfa bir kez anahtar ister: robotun `.env` dosyasındaki `SENTRY_API_KEY` değeri. Tarayıcı onu saklar. `/config` ayarları uzaktan bu anahtarla da değişmez, `security.admin_keys` ister.
- **Sayfalar:** Sahne, Kamera, Hafıza, Kayıtlar ve Sistem tek sayfanın içindedir (`web/index.html`); adresin sonundaki `#kamera`, `#hafiza`, `#kayit`, `#sistem` doğrudan açar. Robot, konuşma hâli ve **Durdur** hepsinde görünür. Az kullanılan ayarlar Sistem → "Bütün ayarlar" ile önceki konsolda açılır (`/console/classic`, `web/classic.html`).
- **Boşta Sıfır CPU Yükü:** Tarayıcı bağlı değilken hiçbir arka plan sorgu döngüsü çalışmaz. SSE uç noktaları yalnızca aktif istemciler varken çalışır ve sekme gizlendiğinde duraklatılır. Robot kapanırken açık sayfalar kapanışı bekletmez (`gateway/readiness.py`, `until_the_end`).
- **Offline Varlıklar:** Sayfalar, yazı tipi, three.js ve robotun 3D modeli yerel olarak `/console/static/*` altından sunulur; dış CDN gerekmez. Tarayıcı bir dosyayı bir kez indirir, sonra yalnız değişip değişmediğini sorar (304).

### Sahne ve Sistem

- **Sahne:** robotun kendi 3D modeli podyumda durur ve o an ne yapıyorsa onu yapar: baş, boyun kolu, kulaklar, paletler, 23 ışık, göz ekranı, karın ekranı, lazerler. Çizimi konsolu açan cihaz yapar, Pi yalnız sayıları gönderir.
- **Veri:** `GET /runtime_console/stage` o anki hâli bütün, `GET /runtime_console/stage/stream` canlı verir (ilk kare bütün, sonrakiler yalnız değişenler). Kaynağı `services/stage.py`; kimsenin ölçmediği değer `null` gelir ve sayfada "veri yok" yazar.
- **Kart yokken** sayfa robotun son istediği hâli gösterir (`arduino_serial/services/last_orders.py`) ve kartın bağlı olmadığını söyler. Karın ekranında yalnız robotun gönderdiği yazı görünür; kartın kendi menüsü görünmez.
- **Buğulu noktalar** (`web/js/spots.js`, parçaların yeri `web/js/parts.js`): robotun üstünde basılabilen her yerde bir nokta durur. Üstüne gelince parçanın adı ve o anki değeri yazar; noktanın içi sarıysa parça cevap vermiyordur. Parça ile birlikte hareket eder, robotun arkasında kalınca kaybolur. Nokta tıklamayı kendi almaz: üstünden sürüklemek yine robotu döndürür; klavyede `Tab` ve `Enter` ile de açılır.
- **Kumanda** (`web/js/hands.js`): noktaya ya da parçanın kendisine basınca açılır: baş, pan servosu, tilt servosu, kulaklar, kamera, kart okuyucu, mesafe sensörü, lazerler, kumanda alıcısı (kumandanın 17 tuşu), fan, karın ekranı, paletler. Kaşlar, halka ve göz ekranı yüzün araçlarını açar. Raspberry Pi ve ana kart gövdenin içindedir, onlar Sistem sayfasındadır. Baş, eliniz çekildikten 6 saniye sonra robota döner. Paletler yalnız düğme basılıyken döner; sayfa susarsa kart `ttl_ms` sonra kendisi durur.
- **Yakınlaştırma:** fare tekeri imlecin olduğu yere yaklaşır, geri çekilince robot yeniden ortaya gelir. Telefonda tek parmak sayfayı kaydırır.
- **Yüzü elle ayarlama** (`web/js/paint.js`, `web/js/faces.js`): sol üstteki yüze basınca açılır. Işıklar tek tek, sürükleyerek ya da topluca seçilip boyanır; gözlere birlikte ya da ayrı ayrı yüz verilir ya da ekrana çizilir. Seçilen, "Duruma göre" denene ya da süresi dolana kadar kalır (gözler: `oled_faces` → `order_stays_s`). Robot dinlerken ve konuşurken kendi hâlini gösterir, sonra seçilene döner. Uç noktalar: `POST /neopixel/paint` (`{"pixels": {"7": "#ff2020", "3": null}}`), `POST /oled_faces/order` (`{"left", "right"}`, `{"picture"}` ya da `{"as_usual": true}`); yüzlerin resimleri `GET /runtime_console/page/yuz`.
- **Halkanın ortası:** hangi ışığın ortada olduğunu robot söyler (`neopixel` → `companion.layout.jewel_center_index`); iki web sayfası ve terminal aynı bilgiyi kullanır.
- **Sistem:** gövde saydamlaşır, 15 parçanın yeri ve canlı değeri görünür: kaş ışıkları, OLED gözler, kamera, Raspberry Pi, RFID, mesafe sensörü, lazerler, kulak motorları, pan ve tilt servoları, kumanda alıcısı (IR), ana kart, fan, 20×4 ekran, palet motorları. Kart, kumandadan gelen son tuşu ve okunan son kartı bildirir (`arduino_serial/services/rfid_handler.py`); fan için yalnız robotun son isteği bilinir.
- **Ayarlar:** `config/config.yml` → `stage` (saniyedeki kare, sürüş hızı ve süresi).
- **Model:** `web/model/` dosyaları `tools/robot_model` ile `SentryBOT.step` dosyasından üretilir.

### Kamera, Hafıza ve Kayıtlar

- **Kamera** (`web/js/eye.js`): canlı görüntü, üstünde gördüğü kişi ve eşyalar; görüntü hakkında soru, eşya arama, yüz öğretme, sahibini takip, izlenecek hedef ve robotun kendi ekranı (resim çizdirme, eski resimler). Kamera akışı yalnız onu gösteren sayfa açıkken istenir.
- **Hafıza** (`web/js/mind.js`): kişiler ve notları, bildikleri ve eşyaların yeri, yerler ve oda haritası, kişilik, ses ve dinleme.
- **Kayıtlar** (`web/js/logs.js`): modül süzgeci, arama, "Yalnız sorunlar". Bir kayda basınca podyumdaki robot o anki hâlini alır; konuşmalarda hâller sırayla gösterilir.
- **Veri:** `GET /runtime_console/page/kamera` ve `GET /runtime_console/page/hafiza` (`services/pages.py`) yalnız o sayfa açıkken sorulur. Olmayan modül `null` ya da boş gelir ve sayfada öyle yazar.
- **O anki hâl:** `GET /runtime_console/moment/{kayıt}` (`services/moments.py`). Her kayıtta robotun bir resmi bellekte tutulur; kaç kaydın tutulacağı `config/config.yml` → `stage.moments` içindedir. Robot kapanınca silinir.

### Önceki konsol (`/console/classic`)

- **Donanım İkizi:**
  - `GET /neopixel/frame` üzerinden gerçek 23 LED RGB tamponu (Jewel `0..6`, Üst Sağ `7..14`, Üst Sol `15..22`) ve dönen kesintisiz hue halesi
  - `GET /oled_faces/frame` üzerinden 128×64 monokrom SSD1306 piksel tamponunun `#38c8ff` camgöbeği kanvasa canlı yansıtılması
- **Göstergeler:** Sıcaklık, gövdedeki sensörlerin en sıcağıdır. Kimsenin söylemediği anahtarlar "kartın ayarında" yazar; ilk basış açar.
- **Hızlı / Dengeli / Derin:** Robotun bir cevap için kaç adım düşünebileceğini seçer ([ayrıntı](../agent_core/README.md#hızlı-dengeli-derin)).
- **Acil durdurma:** Düğme ancak kart cevap verince "durduruldu" yazar; durum ve çözme düğmesi web ve terminal konsolunda aynı kaynaktan gelir (`arduino_serial/services/estop_state.py`).
- **Güvenlik:** Uzak LAN istemcilerinde `/runtime_console/*` okumaları ve tüm `POST` komutları `X-API-Key` / `?api_key=` (Gateway güvenliği) ve opsiyonel `SENTRYBOT_RUNTIME_CONSOLE_TOKEN` (`X-Auth-Token`) ile korunur; `/runtime_console/healthz` sağlık probu açıktır.

## Kayıtların ortak düzeni

- `story.py` bütün kayıtları dinler ve konuşmaları tek blok hâline getirir: ne duydu, ne yaptı, ne cevap verdi, kaç saniye sürdü. Terminal (`dashboard.py`) ve web aynı anlatımı kullanır.
- Dokuz modül, dokuz renk; renkler ve kısa Türkçe cümleler `config/sentences.yml` içindedir. Kuralı olmayan bilgi satırı gösterilmez, uyarı ve hatalar her zaman gösterilir. Tekrar eden satır bir kez yazılır.
- Teknik metnin tamamı `logs/sentry.log` dosyasındadır. `config/config.yml` → `mode: compact` ham satırları terminale de yazar.

## Terminal Konsolu (TUI)

`python sentrybot.py` robotu arka planda başlatır ve terminal konsolunu açar. `--no-run` robotu başlatmaz, çalışan bir robota bağlanır; başka bilgisayardaki robot için `SENTRY_GATEWAY_URL` ve `SENTRY_API_KEY` verilir.

| Ekran | İçinde ne var | Dosya |
|---|---|---|
| **1 Akış** | Solda robotun yüzü, hâli ve modüllerin hareket çizgileri; ortada konuşmalar ve kayıtlar; sağda seçili konuşmanın süresi, son sekiz cevabın ilk sesi, teknik ayrıntı | `tui/flow.py` |
| **2 Parçalar** | Baş ve gövde, Ses, Görme (kameranın küçük görüntüsüyle), Beyin, Hâl, Bilgisayar | `tui/parts.py` |
| **3 Kumanda** | Baş, paletler, yüz ifadesi, ışık rengi, kulaklar, lazerler, sınama, yeniden başlatma, kapatma | `tui/hands.py` |
| **4 Ayarlar** | Sık değişenler; altında bütün ayar dosyaları | `tui/settings.py` |

| Tuş | İş |
|---|---|
| `1`-`4`, `F1`-`F4` | Ekran |
| `X` | Durdur, sonra devam et |
| `S` | Konuşmayı kes |
| `Enter`, `D` | Seçili kaydı, bütün kayıtları ayrıntılı göster |
| `E`, `/`, `Esc` | Yalnız sorunlar, ara, hepsini göster |
| `Ctrl+L`, `Ctrl+S` | Listeyi temizle; kayıtları `logs/exports` içine yaz (dosya düzenleyicide: dosyayı kaydet) |
| Yön tuşları, `Shift` + yön | Kumanda'da baş, paletler |
| `I`/`F7`, `M`/`F8`, `T`/`F6` | Bu bilgisayar, hafıza, tema |
| `Ctrl+P` | Komut ara |
| `Ctrl+R`, `Ctrl+K` | Robotu yeniden başlat, kapat (önce sorar) |
| `Q`, `Ctrl+C` | Çık; robot çalışıyorsa ikinci basışta. Yazı kutusunda seçili metin varken `Ctrl+C` kopyalar |

- **Veri** web konsoluyla aynıdır (`/runtime_console/stage/stream`). Kimsenin ölçmediği değerin yerinde "veri yok" yazar. Robot henüz açılmadıysa ya da çöktüyse kayıtlar `logs/sentry.log` dosyasından okunur.
- **Durdur:** robotun durduğu görülmeden "durdu" yazmaz. Tuşa art arda basmak durdurmayı çözmez; araya `config/config.yml` → `tui.rearm_after_s` kadar süre girmelidir.
- **Kapatma:** robot programına kapanması için `tui.closes_within_s` kadar süre verilir (hafızasını kaydeder). Kapanmazsa zorla kapatılır ve listede öyle yazar.
- **Paletler** her basışta yarım saniye gider ve kart kendisi durur, çünkü terminal tuşun bırakıldığını bildirmez. Sürekli sürüş web konsolundadır.
- **Ayarlar:** değişiklik önce çalışan robota gider (`/config/runtime/set`, `/agent/persona/select`), sonra `config/agent.yaml` içinde yalnız o değer değişir; yorumlar yerinde kalır. Robotun kabul etmediği değer dosyaya yazılmaz. Dil seçimi robot kapanınca unutulur.
- **Dar pencere:** 142 sütunun altında sağ, 96 sütunun altında sol bölüm gizlenir.
- **Temalar** `themes.py` içindedir; seçilen tema `config/tui_theme.txt` dosyasında durur (varsayılan `sentry-crimson`, listede "Sentry"). Ekranların görünüşü `tui/look.tcss`, süreler ve adımlar `config/config.yml` → `tui` içindedir.
- **Testler:** `tests/modules/runtime_console/test_terminal_*.py`. Yeni bir tuş testsiz eklenirse test hata verir.
- `modules/runtime_console/logwrapper`: `logs/` dosya rotasyonu ve bellek içi halka tampon (`/logs/` API).
