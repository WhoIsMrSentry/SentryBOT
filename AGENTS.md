# SentryBOT V5 — AI Agent Kuralları (Antigravity)

> Bu dosya Antigravity tarafından workspace kuralı olarak doğrudan okunur. Keşif için `codebase-memory` MCP grafiği, kurallar için `.agents/rules/`, PR şablonları için `.github/` kullanılır.

## Mimari & Keşif
- **Tek kart denetleyici:** ESP32-S3-WROOM-1 N16R8 (`arduino/firmware/xMain/`) + Wi-Fi HTTP (`esp_http`, `sentrybot-2.local:8080`) / USB Type-C NDJSON fallback.
- **Sistem 1 / Router:** `modules/agent_core/services/system1_cascade.py` (`system1_rules` → `system1_embed` `models/multilingual-e5-small` + `System1Engine` affect/filler/policy kabuğu).
- **Görsel Çıktı & Üretim:** Donanımdan bağımsız `modules/visual_output/display` + tek uzak sunucu `services/remote_server` (beyin, ses, resim; tek adres, tek anahtar).
- **Kod keşfi:** Modül, sınıf, endpoint ve çağrı zincirleri için öncelikle `codebase-memory` MCP araçlarını (`search_graph`, `trace_path`, `get_code_snippet`) kullan.

## Kritik Kurallar
1. **DryCode & Sadelik:** Tekrar yok, tek sorumluluk, kısa fonksiyonlar, ortak helper/mapping kullanımı.
2. **Modül Yapısı:** `x<Name>Service.py` + `config_loader.py` + `config/config.yml` + `api/router.py` (Gateway `modules/gateway/services/bootstrap*.py` ve `config/config.yml` üzerinden bağlanır).
3. **Arduino / ESP32-S3 Kontratı:** Donanım payload'ları yalnızca `modules/arduino_serial/contract.py` içindeki `build_*` yardımcılarıyla üretilir; elle `{"cmd": ...}` sözlüğü YASAKTIR. Kontrat değişikliğinde `contract_validators.py` ve `tests/modules/arduino_serial/` birlikte güncellenir.
4. **Konfigürasyon:** Hardcode ayar YASAK; tüm varsayılanlar `config/config.yml` / `config/agent.yaml` üzerinden okunur. `.env` ve `arduino/firmware/xMain/local_config.h` asla commit edilmez.
5. **Test & CI:** Her modülde smoke test (`tests/` altında) zorunludur. Değişiklik sonrası `ruff check .`, `python tools/ci/robot_safety_ci_guard.py --skip-tests` ve ilgili `pytest` paketi doğrulanır.
6. **Dokümantasyon & PR:** Kod değiştiğinde ilgili `README.md` / `architecture_*.md` güncel tutulur; PR açarken `.github/pull_request_template.md` şablonu doldurulur.
