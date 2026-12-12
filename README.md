# <p align="center">
  <img src="https://raw.githubusercontent.com/WhoIsMrSentry/SentryBOT/dev/docs/assets/bot.gif" alt="SentryBOT demo" width="640" />
</p>

# SentryBOT – Modüler İki Ayaklı Yoldaş Robot Platformu

[![Pytest](https://github.com/WhoIsMrSentry/SentryBOT/actions/workflows/pytest.yml/badge.svg?branch=main)](https://github.com/WhoIsMrSentry/SentryBOT/actions/workflows/pytest.yml)
[![PR Labeler](https://github.com/WhoIsMrSentry/SentryBOT/actions/workflows/labeler.yml/badge.svg)](https://github.com/WhoIsMrSentry/SentryBOT/actions/workflows/labeler.yml)
[![Sync Labels](https://github.com/WhoIsMrSentry/SentryBOT/actions/workflows/labels-sync.yml/badge.svg)](https://github.com/WhoIsMrSentry/SentryBOT/actions/workflows/labels-sync.yml)
[![Relabel Open PRs](https://github.com/WhoIsMrSentry/SentryBOT/actions/workflows/relabel-open-prs.yml/badge.svg)](https://github.com/WhoIsMrSentry/SentryBOT/actions/workflows/relabel-open-prs.yml)

[![License](https://img.shields.io/github/license/WhoIsMrSentry/SentryBOT)](LICENSE)
[![Last Commit](https://img.shields.io/github/last-commit/WhoIsMrSentry/SentryBOT)](https://github.com/WhoIsMrSentry/SentryBOT/commits/main)
[![Open Issues](https://img.shields.io/github/issues/WhoIsMrSentry/SentryBOT)](https://github.com/WhoIsMrSentry/SentryBOT/issues)
[![Closed Issues](https://img.shields.io/github/issues-closed/WhoIsMrSentry/SentryBOT)](https://github.com/WhoIsMrSentry/SentryBOT/issues?q=is%3Aissue+is%3Aclosed)
[![Open PRs](https://img.shields.io/github/issues-pr/WhoIsMrSentry/SentryBOT)](https://github.com/WhoIsMrSentry/SentryBOT/pulls)
[![Closed PRs](https://img.shields.io/github/issues-pr-closed/WhoIsMrSentry/SentryBOT)](https://github.com/WhoIsMrSentry/SentryBOT/pulls?q=is%3Apr+is%3Aclosed)

SentryBOT; **Raspberry Pi 5** + tek kartlı **ESP32-S3-WROOM-1 N16R8** tabanlı, modüler bir yoldaş robot ve mikroservis mimarisidir. Tüm yetenekler bağımsız modüller hâlinde tasarlanır ve tek bir FastAPI Gateway (`:8080`) üzerinden sunulur. Gerçek zamanlı motor, sensör ve durum LED'i kontrolünü ESP32-S3 (`arduino/firmware/xMain`) Wi-Fi HTTP (`esp_http`) veya USB Type-C NDJSON üzerinden üstlenirken; ASR/DoA, TTS, yüz/VLM algısı, LLM orkestrasyonu ve ekran soyutlaması Pi5 üzerinde çalışır. GPU gerektiren görsel üretim (`ComfyUI`), ağır multimodal çıkarım ve uzak TTS işlemleri ise PC yan servislerine (`services/remote_*_server`) köprülenir.

Ana hedefler:
- Basit, temiz, DryCode odaklı modüller
- Her modül hem kütüphane (import) hem servis (run) olarak çalışabilir
- Tüm konfigürasyonlar YAML dosyalarındadır (`config/agent.yaml` + modül `config/config.yml`) ve ortam değişkenleriyle override edilebilir
- Alt seviye gerçek zamanlı I/O işlerini tek kartlı ESP32-S3 üstlenir; ağır LLM, VLM ve görsel üretim işleri uzak GPU istemcilerine (PC) köprülenir


## Neler Yeni? (Öne Çıkan Son Geliştirmeler)

- **Tek Kartlı ESP32-S3 N16R8 Geçişi (`arduino/firmware/xMain`):** Eski çift kartlı (`Arduino Mega + esp_bridge`) yapı kaldırıldı; NVS kalıcı ayar, IRAM kesmeleri, yerleşik `GPIO 48` durum NeoPixel LED'i, LEDC servo/buzzer sürücüleri, gömülü S3 cockpit web arayüzü ve `800ms` heartbeat uyumu eklendi.
- **System 1 Hibrit Cascade (`rules → e5-small ONNX`):** Eski ağır nöral runtime yerine `models/e5-small-onnx` (`multilingual-e5-small`) + `<1ms` deterministik kurallar (`system1_rules`) ile Türkçe/İngilizce niyet yönlendirme ve duygu/aciliyet refleksi sağlandı.
- **Çift Dilli Companion & Çok Dilli Ses (`autonomy`, `agent_core`, `voice`):** TR/EN dinamik yanıt dili, sahne `text_en` çevirileri, prosodi uyarlaması, `extract_language_signals` fonetik/morfolojik STT puanlayıcısı ve çift mikrofon mesafesi (`0.1051m`) kalibrasyonu eklendi.
- **Donanımdan Bağımsız Ekran & PC ComfyUI Görsel Üretim (`display` + `remote_image_server`):** Fiziksel ekran donanımından bağımsız `DisplaySink` (`virtual` galeri arka ucu, `/display/*`) ve PC tarafında Ollama ile aynı GPU VRAM'i paylaşan ComfyUI MiniMax H3 servisi (`services/remote_image_server`) eklendi; `agent_core` içine `generate_display_image`, `display_show_text`, `display_clear`, `get_display_status` araçları bağlandı.
- **Tri-Layer Agent Mimarı (`agent_core`):** Robotun kararları 3 katmanlı (`Router/Planner → Uzman Sub-Agent'lar → Ana Persona`) pipeline, kalıcı `GoalStore` (`sqlite`) ve `DecisionTraceStore` ile yönetilir.
- **Social DB & Bilişsel Hafıza:** Kişiler, yüzler, ilişkiler, anılar ve ritüeller SQLite + FTS5 + E5 vektör indeksinde yönetilir.
- **OLED Faces, NeoPixel & Expression Director:** SSD1306 I2C OLED göz ifadeleri, WS2812 NeoPixel şerit efektleri ve kulak servoları tek ortak duygu sözlüğü (`common.emotion_vocab`) üzerinden zaman uyumlu çalışır.
- **Uzak GPU Yan Servisleri (`services/`):** `remote_image_server` (ComfyUI), `remote_multimodal_server` (uzak VLM/OCR) ve `remote_tts_server` ile RPi5 yükü PC'ye aktarılabilir.


## Mimari Genel Bakış

- Donanım: Raspberry Pi 5 (ana bilgisayar) + tek kartlı **ESP32-S3-WROOM-1 N16R8** (`arduino/firmware/xMain`) + isteğe bağlı PC GPU sunucusu
- İletişim: ESP32-S3 ile Wi-Fi HTTP (`http://sentrybot-2.local:8080`, `esp_http`) veya USB Type-C NDJSON (`serial`); modüller arası HTTP (FastAPI)
- Gateway: Tüm modül router’larını tek FastAPI sürecinde birleştirir (varsayılan: `0.0.0.0:8080`)
- Konfigürasyon: Merkezi `config/agent.yaml` ve her modül altında `config/config.yml`; canlı düzenleme için Config Center
- Loglama: Merkezi log wrapper; dosya + bellek içi halka buffer (`logs/`)

Başlatıcı akış (varsayılan): `sentrybot.py` -> TUI (Control Center) arayüzünü başlatır ve arka planda run_robot.py'yi çalıştırır.


## Robot Ne Yapar? (Yetenekler)

Algılama, karar ve ifade zinciriyle çalışan SentryBOT’un yetenekleri modüllere ayrılmıştır. Aşağıda her bir alan için kapsam, tipik veri akışı, önemli uç noktalar ve sınırlar özetlenmiştir.

- Hareket/Donanım
	- Arduino Seri Köprü (modules/arduino_serial)
		- Kapsam: servo/stepper sürüş, IK pozları, otur/kal kalk, IMU okuma, telemetry, emergency stop.
		- Veri akışı: Pi5 ↔ Arduino NDJSON satır tabanlı mesajlar; arkaplanda non-blocking okuyucu, heartbeat.
		- Örnek: POST `/arduino/request` body `{ "cmd": "set_pose", "pose":[...], "duration_ms":1200 }`
		- Sınırlar: Seri port stabilitesi; AUTO port bulma başarısızsa `ARDUINO_PORT` ile zorlayın.
	- PiServo “Kulaklar” (modules/expression/piservo)
		- Kapsam: sol/sağ servo ile duygu jestleri ve basit jestler (wakeword/sound).
		- API: `POST /piservo/set?left=90&right=90`, `POST /piservo/emotion?name=joy`
		- Sınırlar: Donanım yoksa simülatör modunda çalışır; PWM/angle sınırları config ile belirlenir.
	- Teşhis & Zamanlama (modules/system_control/diagnostics, modules/system_control/scheduler)
		- Diagnostics API: `/diagnostics/run`, `/diagnostics/report` — modül sağlıklarını zincir hâlinde kontrol eder; gecikme ve tekrar eden hataları da değerlendirir.
		- Scheduler API: `/scheduler/jobs` — basit async periyodik görevler, HTTP ping işleri; runtime görev ekleme/silme de desteklenir.

- Duyular
	- Kamera (modules/camera)
		- Kapsam: PiCamera2/OpenCV backend; çözünürlük, FPS, JPEG kalitesi ayarlanabilir, son kare yayımcısı.
		- Kullanım: Gateway ile `/camera/*` altında stream ve snapshot uçları (modül README’sine bakın).
		- Sınırlar: PiCamera2 sürücü/firmware gereksinimleri; düşük ışıkta hız/kalite ayarı gerekebilir.
	- VLM Bridge (modules/vlm_bridge)
		- Kapsam: OpenCV tabanlı yüz algılama/tanıma ve takip; dış işlemci sonuçlarını Pi5’e HTTP ile yollar.
		- API: `POST /vlm/track { head_tilt, head_pan, drive? }` → Arduino “track” komutuna köprü.
		- Not: `POST /vlm/mode` ile objects/people/ocr/depth gibi yetenekler tek tek açılıp kapatılabilir.
		- Sınırlar: Ağ gecikmesi; kontrol döngüsünde stabilite için sınırlamalar (slew/ölü bant) önerilir.
	- Konuşma Tanıma (modules/voice/speech)
		- Kapsam: SpeechRecognition ile çok dilli Google STT; I2S mikrofon; stereo’da DoA hesaplar.
		- API: `/speech/start`, `/speech/stop`, `/speech/last`, `/speech/direction`, `/speech/track/*`
		- Veri akışı: ALSA → çerçeveler → SpeechRecognition / Google STT → metin; stereo ise GCC-PHAT → açı.
		- Sınırlar: DoA için stereo şart.
	- Telemetri & Durum (modules/system_control/telemetry, modules/system_control/state_manager)
		- Telemetry: `/telemetry/metrics` Prometheus; `/telemetry/events` ham olay yayımı.
		- State Manager: `/state/get`, `/state/set/emotions`, `/state/set/<key>` — global durum ve duygular için kalıcı anahtar/değer desteği.

- İfade/Arayüz
	- Speak (TTS) (modules/voice/speak)
		- Kapsam: pyttsx3 veya Piper ile offline TTS; base64 WAV oynatma; ALSA çıkış cihazı seçimi.
		- API: `/speak/say { text, engine? }`, `/speak/play { data: base64-wav }`
		- Sınırlar: Piper için model/binary gerekir; ses cihazı eşleşmesi (ALSA) şarttır.
	- NeoPixel (modules/visual_output/neopixel)
		- Kapsam: Donanım/simülatör otomatik; ileri seviye animasyonlar ve duygusal renk paletleri.
		- API: `/neopixel/fill`, `/neopixel/effect`, `/neopixel/emote`, `/neopixel/animate`
		- Sınırlar: LED sayısı ve hız config’den alınır; ağır animasyonlarda CPU yükü artabilir.

		# NeoPixel API (user-facing notes)
		- `GET /neopixel/animations` — returns a curated, human-friendly list of available animations. Use `?show_all=true` to see every registered animation key.
		- `GET /neopixel/emotions` — returns a simple list of emotion names (e.g. `admiration`, `joy`). Color codes are intentionally hidden from the UI; the service will pick a random palette variant when an emotion is triggered.
		- `POST /neopixel/animate` — accepts a JSON body with fields `name` (animation key), optional `color` ("R,G,B" or "#RRGGBB") or `r,g,b` channels, optional `emotions` (list) and `iterations`.
		  Example body: `{ "name": "WAVE", "color": "0,255,255", "iterations": 2 }`
		- `POST /neopixel/emote` — convenience endpoint. Accepts `emotion` (single name), `emotions` (list) or `text`. If an `emotion` is provided, the server will randomly select one of the palette variants for that emotion and display it (no palette codes are returned in the API response for UI simplicity).
		- Behavior: The driver will attempt to play animations using the native Pi driver when available (hardware-accelerated). If the native driver does not support an animation name the server will fall back to Python implementations.
	- Interactions (modules/expression/interactions)
		- Kapsam: Kurallara göre NeoPixel efektleri tetikleme; CPU sıcaklık/yük, ağ burst, olaylar.
		- API: `/interactions/event`, `/interactions/effect`, `/interactions/base`, `/interactions/state`
		- Sınırlar: NeoPixel servisi yoksa no-op; gelişmiş segment/mask için API genişlemesi önerilir.
	- Animasyon (modules/expression/animate)
		- Kapsam: YAML tanımlı servo poz sekansları; `xAnimateService.run('name')` ile tetikleme.
		- Şema örneği: `name`, `loop`, `steps[{ pose[], duration_ms|hold_ms }]`.
	- Bildirimler (modules/system_control/notifier)
		- Kapsam: Telegram/Discord köprüleri; test ucu ve basit metin gönderimi.
		- API: `/notify/telegram`, `/notify/discord`, `/notify/test`

- Zeka
	- AI Sağlayıcı / LLM (modules/ai_provider)
		- Kapsam: Kişilik (persona) yönetimi ile LLM sohbet; modül içi persona klasör yapısı.
		- API: `/ollama/chat`, `/ollama/persona`, `/ollama/personas`, `/ollama/persona/select`
		- Veri akışı: Speech → AI Provider (`OllamaClient.chat`) → Speak; Interactions/NeoPixel opsiyonel duygusal tepki verebilir.


## Hızlı Başlangıç

1) Bağımlılıkları yükle (opsiyonel kolay kurulum scriptleri):
	 - Windows PowerShell veya Linux’ta kök dizinden çalıştırın: `python scripts/install_all_requirements.py` ya da `bash scripts/install_all_requirements.sh`
	 - Donanım/harici yazılımlar (piper, ffmpeg, avrdude vb.) için ilgili modül README’lerine bakın

2) Gateway’i başlat (önerilen üretim modu):
	 - `python scripts/run_robot.py` (veya TUI ile `python sentrybot.py`)
	 - Varsayılan adres: `http://localhost:8080`
	 - Örnek sağlık kontrolleri: `/neopixel/healthz`, `/speech/healthz`, `/arduino/healthz`

3) Tek modül olarak çalıştırma (geliştirme/test):
	 - Örnek: NeoPixel Servis → `uvicorn modules.visual_output.neopixel.xNeopixelService:create_app --factory --host 0.0.0.0 --port 8092`
	 - Örnek: Speech API → `python -m modules.voice.speech.xSpeechService --api`

Notlar:
- RPi5 üzerinde ALSA ses cihazları ve I2S mikrofon kart(lar)ı için sistem düzeyinde ayarlar gerekebilir (modül README’lerine bakın).
- Arduino bağlantısı için port otomatik bulunur; gerekirse `ARDUINO_PORT` ve `ARDUINO_BAUD` ile override.


## Docker ile Çalıştırma

Kök dizinde hazır Docker dosyaları bulunur:
- `Dockerfile`
- `docker-compose.yml`
- `modules/gateway/config/config.docker.yml`
- `docker-compose.full.yml`
- `modules/gateway/config/config.docker.full.yml`
- `docker-compose.rpi.yml`
- `modules/gateway/config/config.docker.rpi.yml`

1) Build + başlat:
	- `docker compose up --build -d`
2) Logları izle:
	- `docker compose logs -f sentrybot-gateway`
3) Durdur:
	- `docker compose down`

Varsayılan Docker konfigürasyonu donanım bağımlı modülleri kapalı getirir ve API çekirdeğini başlatır.

Full profil (tüm modüller include, autostart kapalı):
- `docker compose -f docker-compose.yml -f docker-compose.full.yml up --build -d`

Raspberry Pi 5 + Arduino profili (donanım modülleri açık):
- `docker compose -f docker-compose.yml -f docker-compose.rpi.yml up --build -d`

- Sağlık kontrolü: `http://localhost:8080/healthz`
- Swagger UI: `http://localhost:8080/docs`
- ReDoc: `http://localhost:8080/redoc`
- Modül include ayarlarını değiştirmek için `modules/gateway/config/config.docker.yml`, `modules/gateway/config/config.docker.full.yml` veya `modules/gateway/config/config.docker.rpi.yml` dosyalarını düzenleyin.
- Alternatif bir gateway config kullanmak için `GATEWAY_CONFIG` environment variable’ını override edin.
- Raspberry Pi/Linux cihaz eşlemeleri `docker-compose.rpi.yml` içinde hazırdır.


## Konfigürasyon

- Gateway yapılandırması: `modules/gateway/config/config.yml`
	- `server.host / server.port` (varsayılan: 0.0.0.0:8080)
	- `include.<module>` anahtarları ile modülleri aç/kapat
- Modül yapılandırmaları: Her modül altında `config/config.yml`
	- Örnek env değişkenleri: `ARDUINO_PORT`, `ARDUINO_BAUD`, `NEO_DEVICE`, `NEO_NUM_LEDS` …
- Kamera, autonomy, VLM ve Ollama servisleri varsayılan olarak `127.0.0.1` dinler. LAN erişimi için ilgili `server.host` değerini `0.0.0.0` yapın veya `CAM_HOST`, `AUTONOMY_HOST`, `VLM_HOST`, `OLLAMA_SERVICE_HOST` ortam değişkenlerini kullanın. Ayrıntı: `docs/PI_DEPLOYMENT_RUNTIME.md`.
- Canlı düzenleme: Config Center UI → `/config/ui` (Gateway açıkken)


## API Haritası (Özet)

Gateway açıkken tüm modül uçları tek porttadır. Genel sağlık uçları: `/<modül>/healthz`.

- Arduino Seri: `/arduino/*` – hello, request/send, telemetry
- VLM Bridge: `/vlm/track` – dış işlemci komut köprüsü
- Kamera: `/camera/*` – API/stream
- NeoPixel: `/neopixel/*` – efektler, duygular, animasyon
- Interactions: `/interactions/*` – kural motoru, event tetikleme
- Speak (TTS): `/speak/*` – say/play
- Speech (ASR/DoA): `/speech/*` – tanıma başlat/durdur, yön, takip
- Speaker ID: `/speaker_id/*` – ses izi kaydı, kimlik doğrulama, füzyon
- Display: `/display/*` – ekran durumu, galeri, görsel üretimi (`remote_image_gen`)
- Ollama / AI Provider: `/ollama/*` – chat, persona yönetimi
- PiServo: `/piservo/*` – kulak jestleri
- Telemetry: `/telemetry/*` – Prometheus `/metrics`, event
- Diagnostics: `/diagnostics/*` – self-check ve rapor
- State Manager: `/state/*` – global durum/emotions
- Scheduler: `/scheduler/*` – iş listesi, dinamik görev ekleme/silme ve sonuç takibi
- Notifier: `/notify/*` – Telegram/Discord köprüleri
- Config Center: `/config/*` – YAML okuma/düzenleme, UI

Detaylar ve örnek istekler her modülün README’sinde mevcuttur.


## Donanım Özeti ve Firmware Detayları

- RPi5 ana bilgisayar + tek kartlı **ESP32-S3-WROOM-1 N16R8** (`arduino/firmware/xMain`) Wi-Fi HTTP (`:8080`) veya USB Type-C üzerinden bağlı
- I2S mikrofon(lar) (`0.1051m` çift mikrofon aralığı) → Çok dilli STT ve GCC-PHAT DoA için
- MAX98357A I2S DAC → hoparlör çıkışı (Speak modülü)
- Yerleşik `GPIO 48` ESP32-S3 durum NeoPixel'i + Pi tarafında WS2812/NeoPixel şerit/Jewel/Stick
- İki mini kulak servosu → PiServo (GPIO 12/13)
- Kamera: PiCamera2 / USB Webcam (`camera.enabled` ile kontrol edilir) ve VLM Bridge
- Gömülü S3 cockpit arayüzü (`arduino/firmware/xMain/index.h`), NVS kalıcı ayarlar (`xNvsStorage.h`), IRAM kesmeli Hall/Ultrasonik, çift LEDC buzzer ve `status_led` / `estop_clear` / `set_servo` / `set_pose` / `stepper` / `laser` / `imu` / `rfid` NDJSON kontratı (`modules/arduino_serial/contract.py`)

Pratik güvenlik ve donanım notları:
- Yerel Wi-Fi kimlik bilgileri `arduino/firmware/xMain/local_config.h` dosyasında tutulur (`.gitignore` kapsamında); şablon için `local_config.h.example` dosyasına bakın.
- Donanım bağlantıları ve pin haritası detayları için `arduino/firmware/xMain/PCB_AGENT_HANDOFF.md` dosyasına bakın.


## Hızlı API Örnekleri

Gateway çalışıyorsa tüm uçlar tek porttadır. Aşağıdaki istekler örnektir:

- Lazerleri kontrol et (Arduino üzerinden)
	- Tek lazer: POST `/arduino/laser/one/1`
	- Her ikisi: POST `/arduino/laser/both`
	- Kapat: POST `/arduino/laser/off`

- NeoPixel duygusal renk gösterimi
	- POST `/neopixel/emote` body: `{ "text": "joy curiosity", "duration": 0.25 }`

- Görüntü işleme köprüsü (dış istemci → servo)
	- POST `/vlm/track` body: `{ "head_pan": 20, "head_tilt": -5 }`

- Konuşma
	- ASR başlat/durdur: `/speech/start`, `/speech/stop`
	- TTS: `/speak/say` body: `{ "text": "Merhaba!" }`

## Modüller (Tek Tek)

- **agent_core** (`modules/agent_core`): 3-katmanlı LLM tabanlı otonom zekâ (Router, Sub-agents, Persona), System 1 Cascade (`rules + e5-small-onnx`), kalıcı hedef/izleme ve ekran/donanım araçları.
- **ai_provider** (`modules/ai_provider`): LLM sohbet, akış ve PersonaRAG yönetimi uçları.
- **arduino_serial** (`modules/arduino_serial`): Tek kartlı ESP32-S3 N16R8 ile Wi-Fi HTTP (`esp_http`) + USB Type-C NDJSON HAL; servo, stepper, IMU, telemetri, watchdog, `status_led`, `estop_clear` ve lazer kontrolü.
- **autonomy** (`modules/autonomy`): Live Mode; çift dilli TR/EN companion motoru, duygu durumu (`MoodManager`), proaktif planlayıcı, sahip koruması ve VLM algı birleştirme.
- **camera** (`modules/camera`): PiCamera2/OpenCV arka ucu, MJPEG/snapshot yayını ve IMX500 on-sensor yayın akışı.
- **cognitive_memory** (`modules/cognitive_memory`): Kişiler, ilişkiler, görülme kayıtları, sohbet geçmişi ve dünya belleği (SQLite + FTS5 + E5 vektör RAG).
- **common** (`modules/common`): Ortak yardımcılar, YAML/konfig yükleyici, HTTP/CB, termal/RAM ve duygu sözlüğü (`emotion_vocab.py`).
- **expression** (`modules/expression`, `semantic`, `piservo`, `animate`, `interactions`): Semantik ifade hakemi, kulak servoları, zaman-kodlu poz sekansları ve etkileşim kuralları.
- **gateway** (`modules/gateway`): Ana FastAPI giriş noktası; tüm modül router'larını, `/healthz` ve `/readyz` kontrollerini toplar.
- **mcp_client** & **mcp_server** (`modules/mcp_client`, `modules/mcp_server`): Dış MCP araç köprüleri ve JSON-RPC/HTTP sunucu arayüzü.
- **runtime_console** (`modules/runtime_console`, `logwrapper`): Textual TUI kontrol merkezi ve merkezi dosya/halka tampon loglama katmanı.
- **system_control** (`modules/system_control`, `state_manager`, `diagnostics`, `telemetry`, `scheduler`, `config_center`, `notifier`): Global durum, tanı, telemetri, zamanlayıcı, konfigürasyon ve bildirim servisleri.
- **visual_output** (`modules/visual_output`, `display`, `neopixel`, `oled_faces`): Donanımdan bağımsız `display` soyutlaması + uzak görsel istemcisi, WS2812 NeoPixel LED efektleri ve SSD1306 prosedürel OLED göz ifadeleri.
- **vlm_bridge** (`modules/vlm_bridge`): Yüz algılama/tanıma (OpenCV), kafa takibi ve uzak GPU multimodal köprüsü.
- **voice** (`modules/voice`, `speech`, `speak`, `wakeword`, `speaker_id`): SpeechRecognition ASR/DoA, Piper/pyttsx3 TTS, OpenWakeWord dinleyici ve konuşmacı kimliklendirme.
- **PC Yan Servisleri (`services/`)**: `remote_image_server` (ComfyUI + GPU koordinatörü), `remote_multimodal_server` ve `remote_tts_server`.


## Tipik Senaryolar

- Hedefe Bak (Görüntü → Servo): Dış istemci görüntüyü işler → `/vlm/track` ile açı gönderir → Arduino (PCA9685) pan/tilt yapar.
- Konuş ve Yanıtla: `/speech/start` ile dinle → metni `/ollama/chat`’e gönder → yanıtı `/speak/say` ile seslendir → Interactions NeoPixel efekt tetikler.
- Duruma Göre Işıklar: Interactions CPU ısısı/yük, ağ burst ve olay akışını izler → NeoPixel’de base/transient animasyonlar oynatır.
- Lazer/LCD/Ultrasonik: `/arduino/laser/*` ile lazerleri tekli/ikili; ultrasonik ölçümleri LCD’de 16×1 uyumlu göster.


## Geliştirici Otomasyonları (GitHub Actions)

Repo, modül merkezli çalışma akışını destekleyen etiketleme ve yardımcı iş akışlarıyla gelir.

- PR Etiketleyici (otomatik)
	- Değişen dosya yollarından `modules/<ad>/...` ile modül adı bulunur ve `module: <ad>` etiketi eklenir.
	- Branch adına göre tür etiketi: `type: feature` (feat/*, feature-*) ve hedef branch etiketi: `target: dev`.
- Etiket Eşitleme
	- Depodaki etiketleri bir YAML tanımıyla senkron tutar (yeni modüllere renkli etiketler).
- Açık PR’ları Geriye Dönük Etiketleme
	- Actions → “Relabel Open PRs” → Run workflow. Değişen dosyalardan modül tespit eder; eksik etiket varsa oluşturur ve uygular.

Önerilen ek iş akışları (isteğe bağlı):
- Lint/Test (Ruff/Black/Pytest) — değişen modüllerle sınırlı koşum
- Arduino derleme kontrolü (`arduino-cli`) — firmware bütünlüğü
- actionlint/yamllint — workflow sağlığı
- pip‑audit/safety ve gitleaks — güvenlik taramaları


## Geliştirme Rehberi (DryCode)

- Her modül tek sorumluluk ve küçük bileşenlerden oluşur
- `x<ModuleName>Service.py` servis başlatıcıdır (app fabrikası + config yükleyici)
- Geliştirme kuralları: `AGENTS.md` ve `.agents/rules/`
- Konfig değerleri yalnızca YAML’dan okunur; kodda hardcode edilmez
- Test edilebilirlik ve loglama önceliklidir


## Modüller ve Belgeler

- Gateway: [modules/gateway/README.md](modules/gateway/README.md)
- Agent Core: [modules/agent_core/README.md](modules/agent_core/README.md)
- Autonomy: [modules/autonomy/README.md](modules/autonomy/README.md)
- AI Provider: [modules/ai_provider/README.md](modules/ai_provider/README.md)
- Arduino Serial: [modules/arduino_serial/README.md](modules/arduino_serial/README.md)
- Cognitive Memory: [modules/cognitive_memory/README.md](modules/cognitive_memory/README.md)
- Common: [modules/common/README.md](modules/common/README.md)
- Camera: [modules/camera/README.md](modules/camera/README.md)
- VLM Bridge: [modules/vlm_bridge/README.md](modules/vlm_bridge/README.md)
- Visual Output (Genel): [modules/visual_output/README.md](modules/visual_output/README.md)
- Display: [modules/visual_output/display/README.md](modules/visual_output/display/README.md)
- NeoPixel: [modules/visual_output/neopixel/README.md](modules/visual_output/neopixel/README.md)
- OLED Faces: [modules/visual_output/oled_faces/README.md](modules/visual_output/oled_faces/README.md)
- Expression (Genel): [modules/expression/README.md](modules/expression/README.md)
- Interactions: [modules/expression/interactions/README.md](modules/expression/interactions/README.md)
- PiServo: [modules/expression/piservo/README.md](modules/expression/piservo/README.md)
- Animate: [modules/expression/animate/README.md](modules/expression/animate/README.md)
- Voice (Genel): [modules/voice/README.md](modules/voice/README.md)
- Speak (TTS): [modules/voice/speak/README.md](modules/voice/speak/README.md)
- Speech (ASR/DoA): [modules/voice/speech/README.md](modules/voice/speech/README.md)
- Speaker ID: [modules/voice/speaker_id/README.md](modules/voice/speaker_id/README.md)
- Wakeword: [modules/voice/wakeword/README.md](modules/voice/wakeword/README.md)
- System Control (Genel): [modules/system_control/README.md](modules/system_control/README.md)
- State Manager: [modules/system_control/state_manager/README.md](modules/system_control/state_manager/README.md)
- Telemetry: [modules/system_control/telemetry/README.md](modules/system_control/telemetry/README.md)
- Scheduler: [modules/system_control/scheduler/README.md](modules/system_control/scheduler/README.md)
- Diagnostics: [modules/system_control/diagnostics/README.md](modules/system_control/diagnostics/README.md)
- Notifier: [modules/system_control/notifier/README.md](modules/system_control/notifier/README.md)
- Config Center: [modules/system_control/config_center/README.md](modules/system_control/config_center/README.md)
- Runtime Console & Logwrapper: [modules/runtime_console/README.md](modules/runtime_console/README.md), [modules/runtime_console/logwrapper/README.md](modules/runtime_console/logwrapper/README.md)
- MCP Client & Server: [modules/mcp_client/README.md](modules/mcp_client/README.md), [modules/mcp_server/README.md](modules/mcp_server/README.md)
- PC Yan Servisleri: [remote_image_server](services/remote_image_server/README.md), [remote_multimodal_server](services/remote_multimodal_server/README.md), [remote_tts_server](services/remote_tts_server/README.md)
- Operasyonlar (Apps / Scripts / Tools): [apps/README.md](apps/README.md), [scripts/README.md](scripts/README.md), [tools/README.md](tools/README.md)


## Katkıda Bulunma

PR’ler ve öneriler memnuniyetle karşılanır. Yeni modül eklerken DryCode kurallarına ve modül şablonuna uyun. Küçük, okunabilir, test edilebilir değişiklikler tercih edilir.


## Sponsor ve Destek

Projeyi surdurulebilir sekilde gelistirmemize destek olmak isterseniz GitHub Sponsors uzerinden sponsor olabilirsiniz:

- https://github.com/sponsors/WhoIsMrSentry

Destek detaylari icin: `.github/SUPPORT.md`


## Lisans

SentryBOT NC-Atif 1.0 (Ticari Kullanim Yasak, Atif Zorunlu) — ayrintilar icin `LICENSE` dosyasina bakin.
