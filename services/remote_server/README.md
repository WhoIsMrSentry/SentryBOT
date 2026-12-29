# Uzak sunucu: tek adres, tek anahtar

Robotun başka bir bilgisayarda yaptırabileceği her şey tek programdadır. Önceki üç ayrı sunucunun
(`remote_tts_server`, `remote_multimodal_server`, `remote_image_server`) yerini aldı.

| Parça | Adres | Ne yapar |
|---|---|---|
| Beyin ve göz | `/api/chat`, `/api/generate`, `/api/embed`, `/api/tags` … | İstekleri Ollama'ya geçirir. Model indirme ve silme dışarıdan yapılamaz. Robot isteği bırakırsa Ollama da durur. |
| Ses | `/tts/synthesize`, `/tts/voices/*` | Robotun kendi sesleri (Piper, EMA). `coqui-tts` kuruluysa kayıttan kopyalanan ses (XTTS; ticari kullanıma kapalı). |
| Resim | `/image/*` | ComfyUI ile resim üretir; önce Ollama'ya ekran kartında yer açtırır. |
| Durum | `/healthz` (anahtarsız, yalnız "buradayım"), `/status` (anahtarla, parça parça) | |
| Ses sayfası | `/studio/` | Tarayıcıdan ses denemek ve kayıt yüklemek için. |

Yüz tanıma, nesne kutuları ve kişi kaydı burada **yoktur**; onlar robotun kendisindedir.

## Güvenlik

- Tek anahtar: `Authorization: Bearer …` (ya da `X-Auth-Token`). Anahtarsız her istek 401 alır.
- En az 24 karakterlik anahtar yoksa program yalnız kendi bilgisayarına açılır, ağa açılmaz.
- Dakikada istek sayısı (`requests_per_minute`) ve istek boyu (`max_body_mb`) sınırlıdır.
- Kameradan gelen resimler diske yazılmaz. Ollama'nın dışarıya açık kapısı yoktur.
- Robot, ev ağı dışındaki bir adrese yalnız `https://` ile bağlanır; anahtarı başka hiçbir adrese göndermez.

## Kiralık bilgisayarda (Docker + NVIDIA)

Depoyu oraya kopyalayın, bir alan adını o bilgisayara yönlendirin, sonra:

```bash
bash services/remote_server/deploy/start.sh robot.ornek.com
```

Komut anahtarı üretir, programı kurar, EMA sesini ve modeli indirir, sertifikayı alır ve robotun `.env`
dosyasına yazılacak iki satırı ekrana basar. Tekrar çalıştırılabilir; anahtar aynı kalır.

- Modeller: `deploy/.env` içinde `SENTRYBOT_SERVER_MODELS="nemotron-3.5-bolt:e4b"`. `brain: true` için robotun
  sohbet modeli (`sentry:latest`) de orada olmalıdır: evde `ollama show sentry --modelfile > sentry.modelfile`,
  orada `ollama create sentry -f sentry.modelfile`.
- Rick gibi özel sesler depoda yoktur; istenirse `data/piper_models/` altına elle kopyalanır. Sunucuda olmayan bir
  ses istenirse robot kendi sesiyle konuşur.
- Alan adı yoksa: iki bilgisayara da Tailscale kurup `deploy/.env` içine `SENTRYBOT_SERVER_PUBLISH=100.x.y.z:8090`
  yazın, `start.sh`'ı adsız çalıştırın, robota `http://100.x.y.z:8090` verin.
- ComfyUI pakette yoktur (modelleri onlarca GB). Kuruluysa `SENTRYBOT_SERVER_PICTURES_ENABLED=true` ve
  `SENTRYBOT_SERVER_PICTURES_COMFY_URL=…`.

## Docker olmadan (evdeki bilgisayar)

```bash
pip install -r services/remote_server/requirements.txt
python -m services.remote_server --new-key      # çıkan satırı .env dosyasına yazın
SENTRYBOT_SERVER_HOST=0.0.0.0 python -m services.remote_server
```

Bütün ayarlar `config.yml` içindedir; her biri ortam değişkeniyle de verilebilir
(`SENTRYBOT_SERVER_PORT`, `SENTRYBOT_SERVER_VOICE_ENABLED`, `SENTRYBOT_SERVER_PICTURES_COMFY_URL` …).

## Robot tarafı

`.env`: `SENTRYBOT_SERVER_URL` ve `SENTRYBOT_SERVER_TOKEN`. Orada ne yaptırılacağı `config/agent.yaml` içindedir:

```yaml
remote_server:
  brain: false      # sohbet ve kamera modeli evdeki bilgisayar yerine orada çalışır
  eyes: true        # evdeki bilgisayar cevap vermezse resimlere orası bakar
  voice: false      # cümleleri orası seslendirir; cevap gelmezse robot kendi sesiyle söyler
  pictures: true    # resimler orada yapılır
```

Adres boşsa robot hiçbir şey sormaz.
