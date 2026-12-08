# Display — Mimari Dokümantasyon

## Genel Bakış
Robotun gelecekte takılacak renkli ekranı için donanımdan bağımsız bir görsel çıktı havuzu (`VirtualDisplaySink`) ve PC’deki ComfyUI (`services/remote_image_server`) için asenkron üretim istemcisi (`RemoteImageGenClient`) sağlar.

## Veri Akışı
```mermaid
flowchart TD
    LLM["Agent Core (generate_display_image)"] --> API["POST /display/generate"]
    API --> SVC["DisplayService (async job)"]
    SVC --> PC["PC remote_image_server (:8092)"]
    PC --> OLLAMA["Ollama VRAM Handoff"]
    PC --> COMFY["ComfyUI MiniMax H3 (:8188)"]
    PC --> SVC
    SVC --> SINK["DisplaySink (virtual / future screen)"]
    SINK --> PREVIEW["GET /display/current/image & /display/preview"]
```
