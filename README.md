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
- Tüm konfigürasyonlar YAML dosyalarındadır: önce modülün `config/config.yml` dosyası, üstüne `config/agent.yaml`, en üste ortam değişkenleri
- Alt seviye gerçek zamanlı I/O işlerini tek kartlı ESP32-S3 üstlenir; ağır LLM, VLM ve görsel üretim işleri uzak GPU istemcilerine (PC) köprülenir


## Neler Yeni? (Öne Çıkan Son Geliştirmeler)

- **Tek Kartlı ESP32-S3 N16R8 Geçişi (`arduino/firmware/xMain`):** Eski çift kartlı (`Arduino Mega + esp_bridge`) yapı kaldırıldı; NVS kalıcı ayar, IRAM kesmeleri, yerleşik `GPIO 48` durum NeoPixel LED'i, LEDC servo/buzzer sürücüleri, gömülü S3 cockpit web arayüzü ve `800ms` heartbeat uyumu eklendi.
- **System 1 Hibrit Cascade (`rules → multilingual-e5-small`):** `<1ms` deterministik kurallar (`system1_rules`) ve Türkçe bilen küçük cümle modeli (`models/multilingual-e5-small`) ile niyet yönlendirme ve duygu/aciliyet refleksi sağlanır. Aynı model hafıza aramasında da anlamca yakın notları bulur.
- **Çift Dilli Companion & Çok Dilli Ses (`autonomy`, `agent_core`, `voice`):** TR/EN dinamik yanıt dili, sahne `text_en` çevirileri, prosodi uyarlaması, `extract_language_signals` fonetik/morfolojik STT puanlayıcısı ve çift mikrofon mesafesi (`0.1051m`) kalibrasyonu eklendi.
- **Donanımdan Bağımsız Ekran & PC ComfyUI Görsel Üretim (`display` + `remote_server`):** Fiziksel ekran donanımından bağımsız `DisplaySink` (`virtual` galeri arka ucu, `/display/*`) ve PC tarafında Ollama ile aynı GPU VRAM'i paylaşan ComfyUI MiniMax H3 servisi (`services/remote_server`, `/image/*`) eklendi; `agent_core` içine `generate_display_image`, `display_show_text`, `display_clear`, `get_display_status` araçları bağlandı.
- **Tri-Layer Agent Mimarı (`agent_core`):** Robotun kararları 3 katmanlı (`Router/Planner → Uzman Sub-Agent'lar → Ana Persona`) pipeline, kalıcı `GoalStore` (`sqlite`) ve `DecisionTraceStore` ile yönetilir.
- **Social DB & Bilişsel Hafıza:** Kişiler, yüzler, ilişkiler, anılar ve ritüeller SQLite + FTS5 + E5 vektör indeksinde yönetilir.
- **OLED Faces, NeoPixel & Expression Director:** SSD1306 I2C OLED göz ifadeleri, WS2812 NeoPixel şerit efektleri ve kulak servoları tek ortak duygu sözlüğü (`common.emotion_vocab`) üzerinden zaman uyumlu çalışır. OLED'deki ağız ve NeoPixel ışığı robotun kendi sesini izler; ışığın tek sahibi vardır (`neopixel/services/companion_leds.py`), dinlenirken efektlere izin verir, konuşma sırasında vermez.
- **Yumuşak Bakış (`vlm_bridge/services/soft_gaze.py`):** Gördüğü kişiye önce gözleri, sonra kafasıyla bakar, arada gözünü kaçırır; kimse yokken etrafa bakınır. Komutlar ve hareketler her zaman önceliklidir.
- **Eşya Bulma (`vlm_bridge/services/object_finder.py`):** "Anahtarım nerede?" deyince önündeki görüntüye, eşyayı son gördüğü yere ve etrafa bakar, bulunca kafasını ona çevirir. Boşta gördüğü eşyaları yeriyle `SocialDB.things`'e yazar; bulamazsa en son ne zaman, nerede gördüğünü söyler.
- **Tek Görüş Merkezi (`vlm_bridge/services/people_list.py`, `scene_text.py`, `model_gate.py`):** Robotun gördüğü herkes tek listededir; ad ancak birkaç bakış anlaşınca verilir. Dil modeli tek Türkçe metin okur. "Elimde ne var?", "sağımda ne var?" gibi sorularda önce büyük resimden eşya listesi çıkarılır (`surroundings.py`, `things_text.py`), cevap bu listeden verilir; sağ ve sol soran kişiye göredir. Kamera kapalıyken "kimse yok" demez.
- **Tek Uzak Sunucu (`services/remote_server`):** Dil modeli ve görme (Ollama), ses ve resim üretimi tek programda, tek adres ve tek anahtarla. İsteğe bağlıdır ve kapalı gelir; robot tarafında yalnız `SENTRYBOT_SERVER_URL` ve `SENTRYBOT_SERVER_TOKEN` gerekir. Yüz tanıma robotta kalır.
- **Parçalarını bilen robot (`gateway/services/body_parts.py`):** Açılışta ve `/healthz` cevabında her parça için "çalışıyor", "SAHTE", "YOK" ya da "kapalı" der; sahte ışık ya da duran kamera sağlam sayılmaz.


## Mimari Genel Bakış

- Donanım: Raspberry Pi 5 (ana bilgisayar) + tek kartlı **ESP32-S3-WROOM-1 N16R8** (`arduino/firmware/xMain`) + isteğe bağlı PC GPU sunucusu
- İletişim: ESP32-S3 ile Wi-Fi HTTP (`http://sentrybot-2.local:8080`, `esp_http`) veya USB Type-C NDJSON (`serial`); modüller arası HTTP (FastAPI)
- Gateway: Tüm modül router’larını tek FastAPI sürecinde birleştirir (varsayılan: `0.0.0.0:8080`)
- Konfigürasyon: Merkezi `config/agent.yaml` ve her modül altında `config/config.yml`; canlı düzenleme için Config Center
- Loglama: Merkezi log wrapper; dosya + bellek içi halka buffer (`logs/`)

Başlatıcı akış (varsayılan): `sentrybot.py` terminal konsolunu açar ve arka planda run_robot.py'yi çalıştırır (ekranlar ve tuşlar: `modules/runtime_console/README.md`). Zaten çalışan bir robot varsa ikincisi açılmaz, öncekini kapatacak komut yazılır; robot sesle kapatılırsa arayüz de kapanır.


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
		- Günlük işler (hava durumu, ses ayarı, unutma) ve dil modeli kapalıyken çalışan komutlar: [modules/agent_core/README.md](modules/agent_core/README.md).
		- Scheduler API: `/scheduler/jobs` — basit async periyodik görevler, HTTP ping işleri; runtime görev ekleme/silme de desteklenir. `/scheduler/reminders` — hatırlatma, alarm ve zamanlayıcı; zamanı gelince robot söyler, yeniden başlatmada kaybolmaz. `/scheduler/watches` — süren görevler ("biri gelirse haber ver", "Ayşe gelince ışığı yak").

- Duyular
	- Kamera (modules/camera)
		- Kapsam: PiCamera2/OpenCV backend; çözünürlük, FPS, JPEG kalitesi ayarlanabilir, son kare yayımcısı.
		- Kullanım: Gateway ile `/camera/*` altında stream ve snapshot uçları (modül README’sine bakın).
		- Sınırlar: PiCamera2 sürücü/firmware gereksinimleri; düşük ışıkta hız/kalite ayarı gerekebilir.
	- VLM Bridge (modules/vlm_bridge)
		- Kapsam: Yüz bulma (YuNet) ve tanıma (SFace), kişi listesi, takip, PC'deki görme modeline (Ollama) tek kapıdan soru.
		- Kişi kartı: gelen kişi modele bir kez gösterilir; yaş yalnız aralık, ifade ve giysi. Kart saklanmaz, cinsiyet yazılmaz.
		- API: `GET /vlm/context/latest` → `{ available, text, context }`; `text` dil modelinin okuduğu metindir. `POST /vlm/faces/register { name }` birkaç açıdan yüz öğrenir, yüz yoksa ya da birden çoksa nedeniyle reddeder.
		- API: `POST /vlm/track { head_tilt, head_pan, drive? }` → Arduino “track” komutuna köprü.
		- Not: `POST /vlm/mode` ile objects/people/ocr/depth gibi yetenekler tek tek açılıp kapatılabilir.
		- Sınırlar: Ağ gecikmesi; kontrol döngüsünde stabilite için sınırlamalar (slew/ölü bant) önerilir.
	- Konuşma Tanıma (modules/voice/speech)
		- Kapsam: Yerel Türkçe tanıma (sherpa-onnx + seda, internetsiz) ve çok dilli Google STT birlikte; I2S mikrofon; stereo’da DoA hesaplar.
		- API: `/speech/start`, `/speech/stop`, `/speech/last`, `/speech/direction`, `/speech/track/*`
		- Veri akışı: ALSA → çerçeveler → ses algılama (Silero, dosyası yoksa ses şiddeti) → yerel tanıma söz sürerken okur, emin değilse Google STT → metin; stereo ise GCC-PHAT → açı.
		- Yerel model: `python scripts/setup/install_stt_model.py` (79 MB, `models/seda-v0.1`). Yoksa yalnız Google kullanılır. Ayarlar: `speech.recognition.local`.
		- Yankı: robot konuşurken kendi sesi mikrofondan çıkarılır (`modules/voice/echo_canceller.py`, ayar `speech.audio.echo_canceller` ve `wakeword.openwakeword.echo_canceller`). Mikrofon ve hoparlör aynı saatte çalışmalı (kafa kartında aynı I2S hattı).
		- Söz sonu sözcüklere göre bulunur: "dur" hemen, biten cümle 0,6 s, süren cümle ("... olursa ve") 1,4 s sessizlikte. Ayarlar: `config/agent.yaml` → `speech.recognition` (`turn`, `vad`).
		- Uyandırma: `speech.wakeword_required: true` iken yalnız "Hey Mycroft"tan sonraki tek cümle dinlenir (`listen_window_sec`, 12 s içinde başlamalı). Öncesinde söylenen robotta kalır, Google'a gitmez, cevaplanmaz. "Hey Mycroft" robot düşünürken ya da konuşurken de geçerlidir: eski cevap bırakılır, yenisi dinlenir (`modules/voice/speech/services/ears.py`). Güvenlik için "dur" uyandırmadan da hareketi ve sesi keser (yerel model gerekir).
		- Televizyon açıkken: cümle, oda susunca değil "Hey Mycroft" diyen kişi susunca biter. Oda, uyandırmadan önceki 10 saniyeden ölçülür; ondan belirgin yüksek olan ses kişinindir (`speech.recognition.caller`, `modules/voice/speech/services/caller.py`). Kişi televizyondan yüksek değilse cümle en geç 8 saniyede kesilir.
		- Kalabalıkta herkes aynı yükseklikteyse sessizlik olmaz ve kimin konuştuğu ses yüksekliğinden anlaşılmaz. O zaman cümle, 1,2 s ses daha gelip yeni sözcük eklenmeyince biter (süren cümlede ve önceden sessiz olan odada 2 s). Anlaşılan söz, sonradan gelen gürültüde kaybolmaz. Ayarlar: `turn.same_words_s`, `turn.first_look_s`. Arkadaki konuşma tek tek anlaşılacak kadar netse sözcükler artmaya devam eder; o zaman eski sınır geçerlidir (`caller.longest_s`, 8 s).
		- Dil seçimi: Google aynı cümleyi hem Türkçe hem İngilizce yazar; yerel tanıma Türkçeyi doğruluyorsa İngilizcesi beklenmez, çürütüyorsa Türkçesi puan kaybeder (`modules/voice/speech/services/second_opinion.py`, ayar `speech.recognition.local.agrees`).
		- Yanlış duyulan adlar ("century" → Sentry): `speech.recognition.misheard_names`. Yalnız belli sözcüklerin yanında yanlış olanlar ("kitap hesabı" → GitHub hesabı): `speech.recognition.misheard_beside`. Seslerin adları nasıl okuyacağı: `speak.tts.piper.pronunciations`.
		- Sesler: hangi dilde kimin konuşacağı `config/agent.yaml` içinde `speak.tts.piper.language_voices` (Türkçe `ema`, İngilizce `glados`). `ema` açık lisanslıdır, `scripts/setup/install_ema_model.py` indirir; dosyası yoksa `piper.voice` ile seçilen ses (`tr`) konuşur. Başka ses terminal konsolundan (Ayarlar → Konuşma sesi) robot çalışırken seçilir ya da `language_voices` altındaki `tr:` satırı değiştirilir. Orada yazan sesler açılışta yüklenir. `rick` sahibinin eğittiği sestir, depoya konmaz: `rick_tr_medium_v1.onnx` ve `.onnx.json` dosyaları yeni makinede `data/piper_models/` içine elle kopyalanır.
		- Olaylar: konuşma başlar başlamaz `speech.user_started`, metin gelince `speech.final` ve `speech.start`, ardından `speech.end`.
		- Sınırlar: DoA için stereo şart.
	- Telemetri & Durum (modules/system_control/telemetry, modules/system_control/state_manager)
		- Telemetry: `/telemetry/metrics` Prometheus; `/telemetry/events` ham olay yayımı.
		- State Manager: `/state/get`, `/state/set/emotions`, `/state/set/<key>` — global durum ve duygular için kalıcı anahtar/değer desteği.

- İfade/Arayüz
	- Speak (TTS) (modules/voice/speak)
		- Kapsam: pyttsx3 veya Piper ile offline TTS; base64 WAV oynatma; ALSA çıkış cihazı seçimi.
		- API: `/speak/say { text, engine? }`, `/speak/play { data: base64-wav }`, `/speak/prepare { text }` (çalmadan önceden seslendirir), `/speak/jobs/{id}?wait_s=1` (iş bitene kadar en çok bu süre bekler)
		- Ses, kart destekliyorsa kaydedildiği hızda çalınır (`speak.audio_out.samplerate: 0`); desteklemiyorsa süzülerek indirilir.
		- Sınırlar: Piper için model/binary gerekir; ses cihazı eşleşmesi (ALSA) şarttır.
	- NeoPixel (modules/visual_output/neopixel)
		- Kapsam: Donanım/simülatör otomatik; ileri seviye animasyonlar ve duygusal renk paletleri.
		- API: `/neopixel/fill`, `/neopixel/effect`, `/neopixel/emote`, `/neopixel/animate`, `/neopixel/paint`
		- Sınırlar: LED sayısı ve hız config’den alınır; ağır animasyonlarda CPU yükü artabilir.

		# NeoPixel API (user-facing notes)
		- `GET /neopixel/animations` — returns a curated, human-friendly list of available animations. Use `?show_all=true` to see every registered animation key.
		- `GET /neopixel/emotions` — returns a simple list of emotion names (e.g. `admiration`, `joy`). Color codes are intentionally hidden from the UI; the service will pick a random palette variant when an emotion is triggered.
		- `POST /neopixel/paint` — gives single lights a colour until they are given back: `{"pixels": {"7": "#ff2020", "3": null}}`.
		- `POST /neopixel/animate` — accepts a JSON body with fields `name` (animation key), optional `color` ("R,G,B" or "#RRGGBB") or `r,g,b` channels, optional `emotions` (list) and `iterations`.
		  Example body: `{ "name": "WAVE", "color": "0,255,255", "iterations": 2 }`
		- `POST /neopixel/emote` — convenience endpoint. Accepts `emotion` (single name), `emotions` (list) or `text`. If an `emotion` is provided, the server will randomly select one of the palette variants for that emotion and display it (no palette codes are returned in the API response for UI simplicity).
		- Behavior: The driver will attempt to play animations using the native Pi driver when available (hardware-accelerated). If the native driver does not support an animation name the server will fall back to Python implementations.
	- Interactions (modules/expression/interactions)
		- Kapsam: Kurallara göre NeoPixel efektleri tetikleme; CPU sıcaklık/yük, ağ burst, olaylar.
		- API: `/interactions/event`, `/interactions/effect`, `/interactions/base`, `/interactions/state`
		- Sınırlar: NeoPixel servisi yoksa no-op; gelişmiş segment/mask için API genişlemesi önerilir.
	- Animasyon (modules/expression/animate)
		- Kapsam: YAML tanımlı servo poz sekansları; `xAnimateService.run('name')` ile tetikleme. `dance` ve `trick` hazır danslardan ve numaralardan birini oynatır (baş, kulak, göz, ışık, melodi; tekerlek yok).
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
	 - Raspberry Pi 5 (4 GB yeter): `bash scripts/install_all.sh` sistem paketlerini, `pi` profilini, ses ve cümle modellerini kurar. Python 3.11 gerekir; sistemde yoksa önce `uv` kurun. `models/face_models` PC’den kopyalanır.
	 - Donanım/harici yazılımlar (piper, ffmpeg, avrdude vb.) için ilgili modül README’lerine bakın

2) Gateway’i başlat (önerilen üretim modu):
	 - `python scripts/run_robot.py` (veya TUI ile `python sentrybot.py`)
	 - Web Operasyon Konsolu: `http://localhost:8080/console` (LAN üzerinden `http://<pi-ip>:8080/console`)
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
- Robotun atlatıp devam ettiği hataların sayacı: `http://localhost:8080/status` → `failures`
- Beyin döngüsünün hızı, bekleyen işler ve son konuşmanın aşama süreleri: `http://localhost:8080/autonomy/state` → `telemetry`
- Robot bunu neden yaptı ya da yapmadı: aynı adreste `telemetry.decisions` (isteklerin puanı ve ret nedeni), insanlardan öğrendikleri `telemetry.reactions`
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
- **Ağ güvenliği:** Bu bilgisayarın dışından gelen her istek, okuma uçları da dâhil, `X-API-Key` ister. Anahtarsız açık yollar yalnız `modules/gateway/config/config.yml` içindeki listelerdir (`exempt_prefixes`: sağlık uçları ve API belgesi; `open_get_prefixes`: konsol sayfası). Şablonlardaki örnek anahtarlar kabul edilmez.
- Kamera, autonomy, VLM ve Ollama servisleri varsayılan olarak `127.0.0.1` dinler. LAN erişimi için ilgili `server.host` değerini `0.0.0.0` yapın veya `CAM_HOST`, `AUTONOMY_HOST`, `VLM_HOST`, `OLLAMA_SERVICE_HOST` ortam değişkenlerini kullanın. Ayrıntı: `docs/PI_DEPLOYMENT_RUNTIME.md`.
- Canlı düzenleme: Config Center UI → `/config/ui` (Gateway açıkken)
- Hiçbir kodun okumadığı bir ayar satırı `tests/test_settings_are_read.py` testinden geçmez.


## API Haritası (Özet)

Gateway açıkken tüm modül uçları tek porttadır. Genel sağlık uçları: `/<modül>/healthz`.

- Arduino Seri: `/arduino/*` – hello, request/send, telemetry, güç kartı (`GET /arduino/power`, `POST /arduino/power/{rail,pi_off,cal,fan}`), `POST /arduino/estop/clear`, `GET /arduino/esp/events` (ESP HTTP için `SENTRYBOT_ESP_API_KEY` gerekir; bkz. [`arduino/README.md`](arduino/README.md#http-güvenliği-ve-pi-bağlantısı))
- VLM Bridge: `/vlm/context/latest` ve `/vlm/context/refresh` – robotun gördükleri; `/vlm/ask` (eşya listesi ve cevap), `/vlm/ocr`, `/vlm/faces/register`, `/vlm/track` – dış işlemci komut köprüsü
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
- Scheduler: `/scheduler/*` – iş listesi, dinamik görev ekleme/silme, sonuç takibi ve hatırlatmalar
- Notifier: `/notify/*` – Telegram/Discord köprüleri
- Config Center: `/config/*` – YAML okuma/düzenleme, UI. Değişen ayar `config/agent.yaml` içinde de yazılıysa orada da değişir; cevaptaki `agent_yaml` bunu söyler

Detaylar ve örnek istekler her modülün README’sinde mevcuttur.


## Donanım Özeti ve Firmware Detayları

- RPi5 ana bilgisayar + tek kartlı **ESP32-S3-WROOM-1 N16R8** (`arduino/firmware/xMain`) Wi-Fi HTTP (`:8080`) veya USB Type-C üzerinden bağlı
- I2S mikrofon(lar) (`0.1051m` çift mikrofon aralığı) → Çok dilli STT ve GCC-PHAT DoA için
- MAX98357A I2S DAC → hoparlör çıkışı (Speak modülü)
- Yerleşik `GPIO 48` ESP32-S3 durum NeoPixel'i + Pi tarafında WS2812/NeoPixel şerit/Jewel/Stick
- İki mini kulak servosu → PiServo (GPIO 12/13)
- Kamera: Pi'de PiCamera2 (IMX500), bilgisayarda kendi web kamerası; `camera.backend: auto` kendisi seçer, `camera.enabled` kapatır. WSL web kamerasını göremez, bu yüzden robot onu Windows'taki `ffmpeg.exe` ile okur (`winget install Gyan.FFmpeg`)
- Güç Kartı (PDB) telemetrisi: `ADS1115` (3× ACS712 ray akımı + giriş gerilimi), `PCF8574P` ray anahtarları (motor / Pi / Pi güç butonu), HP 19.5 V adaptör ↔ pil algılama, kimyaya göre pil `%` + kalan süre, `%15` uyarı / `%10` motor kesme / `%5` Pi temiz kapatma; PDB OLED + LCD `POWER` sayfası (ayrıntı: [`arduino/README.md`](arduino/README.md#güç-kartı-pdb-telemetrisi-ve-pil-yönetimi))
- Gömülü web kokpiti (`arduino/firmware/xMain/web/cockpit.html` → `tools/build_cockpit.py` → `index.h`), 41 sayfalık ortalı 20×4 LCD menüsü, Wi-Fi ile güncelleme ve kalıcı olay kaydı, NVS kalıcı ayarlar (`xNvsStorage.h`), analog Hall enkoder (`esp_timer` ADC, JP_H0/1 `1-2`) / IRAM kesmeli ultrasonik, çift LEDC buzzer ve `status_led` / `estop_clear` / `set_servo` / `set_pose` / `stepper` / `laser` / `imu` / `rfid` NDJSON kontratı (`modules/arduino_serial/contract.py`)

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

- **agent_core** (`modules/agent_core`): 3-katmanlı LLM tabanlı otonom zekâ (Router, Sub-agents, Persona), System 1 Cascade (`rules + multilingual-e5-small`), kalıcı hedef/izleme ve ekran/donanım araçları. Pil yüzdesi ve sahne yalnız güncelse LLM'e verilir (`sensor_loop.battery_interval_s`, `scene_max_age_s`). Her soruya yalnız ilgili araçlar eklenir (`agent.tool_picker`), sohbette düşünme kapalıdır (`llm.chat_think`), cevap gecikirse kısa bir dolgu söylenir (`tri_layer.system1.filler.after_s`). Cevabın ilk satırı tek sözcük duygudur: söylenmez, yüz ve ışık onu gösterir; modelin düz metin yazdığı araç çağrıları da burada ayıklanıp çalıştırılır (`services/written_calls.py`). Model konuşulan dilde düşünür; Google Çeviri köprüsü yedektir ve kapalıdır (`translation.enabled`). Görülenle ilgili soruda model cevaplamadan önce kameraya bakılır (`agent.look_first`, `services/look_first.py`, soruyu `services/seeing_question.py` tanır); hızlı karar (System 1) kamerada görüneni okumaz. Model cevabın ortasında kesilirse kısa bir özür söylenir (`modules/common/abortable.py`).
- **ai_provider** (`modules/ai_provider`): LLM sohbet, akış ve PersonaRAG yönetimi uçları.
- **arduino_serial** (`modules/arduino_serial`): Tek kartlı ESP32-S3 N16R8 ile Wi-Fi HTTP (`esp_http`) + USB Type-C NDJSON HAL; servo, stepper, IMU, telemetri, watchdog, `status_led`, `estop_clear` ve lazer kontrolü. Pi'den giden her sürüş komutu süre sınırı (`ttl_ms`) taşır; durdurma komutu bağlantı beklemesinde bile denenir. Acil durdurmanın gerçek durumu (`services/estop_state.py`) iki konsolda da görünür; istek karta ulaşmadıysa "durduruldu" denmez. Hiç cevap vermemiş kart "koptu" sayılmaz; hareket sürerken bu istisna geçmez. Kartın ölçtüğü pil tek yerde toplanır (`services/power_state.py`); beyin, yüz ve konsollar oradan okur.
- **autonomy** (`modules/autonomy`): Live Mode; çift dilli TR/EN companion motoru, duygu durumu (`MoodManager`), proaktif planlayıcı, sahip koruması ve VLM algı birleştirme. "Dur" sözü LLM beklenmeden tekerlek durdurma komutuna çevrilir (`spinal_cord_reflex.py`). Beyin döngüsü yalnız karar verir, hiçbir çağrıyı beklemez: LLM, sahne, ışık ve hafıza işleri arka plan şeritlerinde (`brain_lanes.py`), her söz kendi iş parçacığında çalışır; söz, kamera olayı ve mod değişikliği döngüyü hemen uyandırır. Kendiliğinden yaptığı her şeyi (selam, uyarı, sohbet, bakma, oyalanma) tek karar merkezi puanlayıp seçer (`decision_center.py`); "sus" denince susar, insanların tepkisinden öğrenir (`reaction_learner.py`). "Sistemi kapat" denince sorar, "evet" gelirse vedalaşıp programı Ctrl+C gibi düzgün kapatır; bilgisayar açık kalır (`brain_parts/shutdown.py`). Ayarlar: `modules/autonomy/config/config.yml` → `defaults`, `senses`, `lanes`, `decision_center`, `companion_needs`, `battery`, `shutdown`. Pil azalınca bir kez söyler ve yorulur (`brain_parts/battery.py`). Sahibin adı `owner.name` ayarındadır; kimin konuştuğu kameradaki yüzden anlaşılır.
- **camera** (`modules/camera`): PiCamera2 (Pi), OpenCV (bilgisayar) ve `ffmpeg.exe` (WSL'den Windows'un web kamerası) arka uçları, MJPEG/snapshot yayını ve IMX500 on-sensor yayın akışı.
- **cognitive_memory** (`modules/cognitive_memory`): Kişiler, ilişkiler, görülme kayıtları, sohbet geçmişi ve dünya belleği (SQLite + FTS5 + E5 vektör RAG). Anlamca arama tek yerdedir (`services/vectors.py`): bütün kayıtlara bakar, model değişince vektörleri arka planda yeniler. Hafıza aramasında robotun kendi "bilmiyorum" cevapları ve soruya yeterince benzemeyen kayıtlar okunmaz (`agent_core/services/worth_recalling.py`, `recall_min_score`).
- **common** (`modules/common`): İnternet araması (`web_extractor.py`: Yahoo ve Wikipedia aynı anda), ortak yardımcılar, YAML/konfig yükleyici, HTTP/CB, termal/RAM ve duygu sözlüğü (`emotion_vocab.py`).
- **expression** (`modules/expression`, `semantic`, `piservo`, `animate`, `interactions`): Semantik ifade hakemi, kulak servoları, zaman-kodlu poz sekansları ve etkileşim kuralları.
- **gateway** (`modules/gateway`): Ana FastAPI giriş noktası; tüm modül router'larını, `/healthz` ve `/readyz` kontrollerini toplar. Aynı süreçteki modüller için beynin sık kullandığı uçlar HTTP yerine doğrudan çağrılır (`services/bootstrap_brain.py`).
- **mcp_client** & **mcp_server** (`modules/mcp_client`, `modules/mcp_server`): Dış MCP araç köprüleri ve JSON-RPC/HTTP sunucu arayüzü.
- **runtime_console** (`modules/runtime_console`, `logwrapper`): `/console` LAN web konsolu (podyumda robotun canlı 3D modeli, yüz ikizi, kumanda, parçaların canlı değerleri; Kamera, Hafıza ve robotun o anki hâlini gösteren Kayıtlar sayfaları; önceki konsol `/console/classic`), terminal konsolu (Akış, Parçalar, Kumanda, Ayarlar; `tui_app.py` ve `tui/`), modül renkli kısa kayıtlar (`story.py`, `config/sentences.yml`) ve merkezi dosya/halka tampon loglama katmanı.
- **system_control** (`modules/system_control`, `state_manager`, `diagnostics`, `telemetry`, `scheduler`, `config_center`, `notifier`): Global durum, tanı, telemetri, zamanlayıcı, konfigürasyon ve bildirim servisleri.
- **visual_output** (`modules/visual_output`, `display`, `neopixel`, `oled_faces`): Donanımdan bağımsız `display` soyutlaması + uzak görsel istemcisi, WS2812 NeoPixel LED efektleri ve SSD1306 prosedürel OLED göz ifadeleri.
- **vlm_bridge** (`modules/vlm_bridge`): Tek görüş merkezi: kişi listesi, yüz tanıma (YuNet + SFace), PC'deki görme modeline tek kapı (soru, eşya arama, yeni kişi, değişen sahne; biri konuşunca kendi bakışını bırakır), adıyla ya da "beni" diye istenen kişinin takibi. Ayarlar: `modules/vlm_bridge/config/config.yml` → `vision.people`, `vision.recognition`, `vision_llm.gate`. Bütün kafa hareketleri tek hakemden (`HeadControlArbiter`) bir kez geçer; takip ayarları `config/agent.yaml` → `vlm_bridge.vision.follow` (kamera açısı, `camera_on_head`, `invert_pan`, `invert_tilt`).
- **voice** (`modules/voice`, `speech`, `speak`, `wakeword`, `speaker_id`): SpeechRecognition ASR/DoA, Piper/pyttsx3 TTS, OpenWakeWord dinleyici ve konuşmacı kimliklendirme.
- **Uzak sunucu** (`services/remote_server`): Ollama'ya kapı, ses ve ComfyUI resimleri; tek komutla kiralık bilgisayara kurulur.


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
- Uzak sunucu: [services/remote_server/README.md](services/remote_server/README.md)
- Operasyonlar (Apps / Scripts / Tools): [apps/README.md](apps/README.md), [scripts/README.md](scripts/README.md), [tools/README.md](tools/README.md)


## Katkıda Bulunma

PR’ler ve öneriler memnuniyetle karşılanır. Yeni modül eklerken DryCode kurallarına ve modül şablonuna uyun. Küçük, okunabilir, test edilebilir değişiklikler tercih edilir.


## Sponsor ve Destek

Projeyi surdurulebilir sekilde gelistirmemize destek olmak isterseniz GitHub Sponsors uzerinden sponsor olabilirsiniz:

- https://github.com/sponsors/WhoIsMrSentry

Destek detaylari icin: `.github/SUPPORT.md`


## Lisans

SentryBOT NC-Atif 1.0 (Ticari Kullanim Yasak, Atif Zorunlu) — ayrintilar icin `LICENSE` dosyasina bakin.

Baskalarindan alinanlar: Turkce ses **EMA Lightning**, Canberk Aslan ([model](https://huggingface.co/canberkkkkkk/ema-lightning), Apache-2.0); ONNX dosyalari ve okuma kurallari [turkish-neural-tts](https://github.com/sewox/turkish-neural-tts) projesinden (Apache-2.0).
