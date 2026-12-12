# SentryBOT — Robot İfade Haritası (Unified Expression Map)

Tek referans: bir olay tetiklendiğinde **OLED yüz**, **NeoPixel LED**, **servo animasyon** ve **kulak (piservo)** nasıl davranır.

Kaynak CSV: [`robot_expression_map.csv`](robot_expression_map.csv)  
NeoPixel detay: [`neopixel_event_mapping.csv`](neopixel_event_mapping.csv)  
Pip göz motoru: `modules/oled_faces/services/eyes/` (upstream `esp-bridge-mcp-robot` uyumlu)

## Mimari akış

```mermaid
flowchart LR
    subgraph triggers [Tetikleyiciler]
        WW[wakeword]
        SP[speech]
        AU[autonomy]
        VI[vision]
        OW[owner]
    end
    subgraph bus [Olay bus]
        INT[interactions events]
        SM[state_manager]
    end
    subgraph expression [İfade katmanları]
        OLED[oled_faces Pip motor]
        NEO[neopixel presets/effects]
        ANI[animate YAML servos]
        PS[piservo ears]
        TTS[speak TTS]
    end
    WW --> INT
    SP --> INT
    AU --> INT
    AU --> OLED
    AU --> NEO
    AU --> ANI
    AU --> PS
    AU --> TTS
    INT --> NEO
    VI --> AU
    OW --> AU
    SM --> OLED
```

## Katman sorumlulukları

| Katman | Modül | Ne yapar |
|--------|-------|----------|
| OLED yüz | `oled_faces` | Pip motor: mood / gesture / activity (`services/eyes/`) |
| LED | `neopixel` | Preset + effect (jewel + stick segmentler) |
| Servo gövde | `animate` | YAML animasyonlar → Arduino `set_pose` |
| Kulak | `piservo` | Duygu ile GPIO PWM kulak pozisyonu |
| Ses | `speak` | TTS + liveliness LED senkronu |
| Orkestrasyon | `autonomy` | Scene steps: event + preset + anim + speak |
| Kural motoru | `interactions` | Event → NeoPixel HTTP kuralları |

## Pip motor senkronu

SentryBOT göz motoru upstream [esp-bridge-mcp-robot](https://github.com/WhoIsMrSentry/esp-bridge-mcp-robot) fork'udur.

```bash
python3 tools/sync_pip_eyes_catalog.py
```

| Katalog | SentryBOT | Upstream-only (port adayı) |
|---------|-----------|----------------------------|
| moods | 32 (+ `smoking` robot özel) | — (tam senkron) |
| gestures | 24 (+ body language) | 12 ortak Pip blinks/gaze |
| activities | 15 (upstream tam set) | — (tam senkron) |

## Örnek olay paketleri

### Wakeword
- **OLED:** `listening` activity
- **NeoPixel:** `TWINKLE` jewel + `BREATHE` base
- **Servo:** head pan/tilt (autonomy scene)
- **Neden:** Kullanıcı dikkatini çek; dinlemeye hazır ol

### Konuşma
- **speech.start:** OLED `thinking` + NeoPixel `PULSE`
- **speech.end:** OLED `normal` + NeoPixel `COMET`
- **speak liveliness:** konuşma süresince `interactions/effect` (ayrı kanal)

### Autonomy body language
| Olay | OLED | NeoPixel | Servo |
|------|------|----------|-------|
| `autonomy.blink` | gesture `blink` | `RANDOM_BLINK` | `blink` |
| `autonomy.look_around` | activity `scanning` | `COMET` | `look_around` |
| `autonomy.stretch` | gesture `look_up` | `WAVE` | `stretch` |
| `autonomy.laugh` | gesture `laugh` | — | — |
| `autonomy.smoke` | gesture `smoke` | — | — (robot özel) |

### Duygu (emotion)
| Duygu | OLED | NeoPixel | Servo |
|-------|------|----------|-------|
| joy | `happy` | preset `emotion_joy` | `look_around` |
| curiosity | `attentive` | preset `emotion_curiosity` | `vision_focus` |
| fear | `scared` | preset `emotion_fear` | — |
| tired | `tired` | preset `emotion_tired` | `stretch` |
| sadness | `sad` | preset `emotion_sad` | tilt down |

Config: `modules/oled_faces/config/config.yml` (`emotion:*` keys) + `modules/autonomy/config/config.yml` (`scenes.emotion_*`)

## ESP32-S3 Tek Kart vs Pip Göz Motoru

| Bileşen | `arduino/firmware/xMain` (ESP32-S3 N16R8) | Pip `oled_faces` |
|---------|--------------------------------------------|------------------|
| Rol | Hareket, sensör, LEDC servo/buzzer ve yerleşik `GPIO 48` durum NeoPixel'i | RPi I2C SSD1306 göz ifadeleri (`services/eyes/`) |
| İletişim | Pi ↔ ESP32-S3 Wi-Fi HTTP (`:8080`) / USB Type-C NDJSON | Doğrudan I2C SSD1306 / Gateway `/oled_faces/*` |

## Güncelleme prosedürü

1. `python3 tools/sync_pip_eyes_catalog.py` (opsiyonel katalog senkronu)
2. Gerekirse `modules/oled_faces/services/eyes/` içine yeni mood/activity ekle
3. `docs/robot_expression_map.csv` dosyasını güncelle

## Manuel tetikleme (otonomi gerekmez)

Tüm motor girdileri `expand_config()` ile `event_map`'e otomatik kayıt olur:

| Yol | Örnek |
|-----|-------|
| Event bus | `activity:debugging`, `gesture:nod`, `emotion:chill` |
| HTTP event | `POST /oled_faces/event` → `{"type": "activity:deploying"}` |
| HTTP manual | `POST /oled_faces/manual` → `{"mode": "animation", "name": "glitch"}` |
| Agent hooks | `agent.debugging`, `agent.deploying`, `agent.chill` (config.yml) |
| Katalog | `GET /oled_faces/catalog` — tüm isimler + event anahtarları |

Legacy kısa adlar: `debug`, `deploy`, `build`, `test`, `ping`, `wait`, `glitch` → `resolve_animation()`.
