# Display Module

**Donanımdan bağımsız (screen-agnostic) yüksek kaliteli görsel gösterim ve PC ComfyUI köprü modülü.**

## Katman
4. Eylem Katmanı (`modules/visual_output/display`)

## Nasıl Çalışır?
- Robot henüz fiziksel ekran donanımına sahip değilken (`screen.backend: virtual`), gelen ve üretilen tüm görseller `storage_dir` içinde atomik olarak saklanır (LRU sınırıyla).
- Fiziksel ekran seçildiğinde `screen.backend`, `screen.width`, `screen.height` ve `screen.fit_mode` ayarları güncellenip yeni bir sink sürücüsü bağlanır; üst katmanlar değişmez.
- `remote_image_gen.enabled: true` olduğunda PC’deki `services/remote_image_server` (ComfyUI + MiniMax H3) üzerinden yüksek kaliteli görsel üretimi **asenkron** tetiklenir ve bitince otomatik ekrana yansıtılır.

## API Endpoint'leri

| Endpoint | Metod | Açıklama |
|----------|-------|----------|
| `/display/healthz` | GET | Sağlık ve uzak sunucu durumu |
| `/display/status` | GET | Ekran konfigürasyonu, aktif kare ve son işler |
| `/display/current` | GET | Aktif görselin metadata bilgisi |
| `/display/current/image` | GET | Aktif görseli ham PNG/JPEG/WebP olarak döner |
| `/display/preview` | GET | Tarayıcıdan canlı ekran önizlemesi (HTML) |
| `/display/show` | POST | Base64 görseli veya galeri `image_id` değerini gösterir |
| `/display/clear` | POST | Ekranı temizler |
| `/display/generate` | POST | PC ComfyUI sunucusuna asenkron görsel üretim işi açar |
| `/display/jobs` / `/display/jobs/{id}` | GET | Üretim işlerini listeler / sorgular |
| `/display/jobs/{id}/cancel` | POST | Aktif üretim işini iptal eder |
| `/display/gallery` | GET | Önbellekteki geçmiş görseller |
