# Remote Image Generation Server

PC tarafında çalışan SentryBOT yüksek kaliteli görsel üretim köprüsüdür. Yerel **ComfyUI** (MiniMax-H3-Image) ve **Ollama** arasında 8 GB VRAM devrini güvenli şekilde yönetir ve üretilen görselleri robotun gelecekteki ekranına uygun boyutta sunar.

## Mimari Akış

1. Robot `POST /image/generate` isteği atar (hemen `job_id` döner, robotu bloklamaz).
2. `GpuCoordinator` (isteğe bağlı) Ollama ile kısa/Türkçe isteği MiniMax H3 için detaylı İngilizce prompta genişletir.
3. 8 GB VRAM çakışmasını önlemek için aktif Ollama modelleri `keep_alive: 0` ile boşaltılır.
4. `ComfyUIClient` API formatındaki MiniMax H3 akışını `COMFY_URL` (`http://127.0.0.1:8188`) üzerine gönderir ve tamamlanmasını bekler.
5. İş bitince ComfyUI `/free` çağrılarak VRAM serbest bırakılır; yüksek çözünürlüklü PNG önbellekte saklanır ve istenirse hedef ekran çözünürlüğüne (`max_width`, `max_height`, `format`) göre ölçeklenerek sunulur.

## Çalıştırma

```bash
pip install -r requirements.txt
python server.py
```

Varsayılan: `http://127.0.0.1:8092`. LAN erişimi için `IMG_HOST=0.0.0.0` ile birlikte `IMG_AUTH_TOKEN` (veya `SENTRYBOT_IMAGE_GEN_AUTH_TOKEN`) tanımlamak zorunludur.

## Endpoint'ler

- `GET /healthz` — VRAM, ComfyUI ve Ollama erişilebilirlik durumu
- `POST /image/generate` — asenkron (veya `wait: true`) görsel üretimi başlatır
- `GET /image/jobs` / `GET /image/jobs/{job_id}` — iş durumu ve ilerleme
- `GET /image/jobs/{job_id}/image` — üretilen görsel (`?max_width=&max_height=&format=png|jpeg|webp&fit=contain|cover`)
- `POST /image/jobs/{job_id}/cancel` — aktif işi iptal eder
- `POST /image/free` — ComfyUI VRAM belleğini manuel temizler
