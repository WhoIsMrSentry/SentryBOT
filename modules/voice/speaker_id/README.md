# SentryBOT V5 — Konuşmacı Kimliği (`modules/voice/speaker_id`)

Konuşma sesinden biyometrik ses izi (`voiceprint`) çıkarımı yaparak aktif konuşmacıyı tanıyan ve çoklu modalite (ses, yüz tanıma, RFID) kimlik sinyallerini birleştiren (`ActiveSpeakerResolver`) modüldür.

---

## Temel Yetenekler

- **16 kHz FFT Ses İzi (`VoiceprintEmbedder`):** Mikrofon PCM verisinden `bands=20` frekans bandı profili ve `min_energy_rms=0.004` enerji kapısı ile konuşmacı embedding'i üretir.
- **EMA & SNR Adaptasyonu:** `ema_update` (`alpha`, `min_similarity`, `min_margin`, `min_snr_db`) sayesinde yüksek kaliteli eşleşmelerde konuşmacı profilini zamanla günceller.
- **Çoklu Modalite Füzyonu (`ActiveSpeakerResolver`):** Ses, görme ve RFID kaynaklı kimlik sinyallerini TTL bazlı güven ağırlıklarıyla tek aktif kimliğe (`resolve_active_identity`) indirger.
- **Kalıcı Depolama (`VoiceprintStore`):** Profilleri JSON dosyasında (`store_path: data/speaker_id.json`, `max_profiles: 16`) saklar.

---

## Konfigürasyon (`config/config.yml`)

```yaml
server:
  host: 127.0.0.1
  port: 8087

enabled: true
sample_rate: 16000
bands: 20
min_energy_rms: 0.004
enroll_min_frames: 30
store_path: data/speaker_id.json
max_profiles: 16
threshold:
  similarity: 0.75
  margin: 0.05
```

---

## REST API (Gateway `/speaker_id/*`)

- `GET /speaker_id/status` — servis, kayıtlı profil ve `identity_fusion` durumu
- `GET /speaker_id/profiles` — kayıtlı konuşmacı profilleri
- `POST /speaker_id/enroll` — `pcm` veya `pcm_b64` ile yeni konuşmacı kaydı (`replace` destekli)
- `POST /speaker_id/identify` — verilen ses örneğini kayıtlı profillerle eşleştirir
- `POST /speaker_id/signal` — dış modalite kimlik sinyali gönderir (`modality`, `person_id`, `confidence`, `ttl_s`, `uid`)
- `GET /speaker_id/active_identity` — birleştirilmiş aktif konuşmacı kimliğini döner
- `DELETE /speaker_id/profiles/{person_id}` & `DELETE|POST /speaker_id/forget/{person_id}` — profil siler
