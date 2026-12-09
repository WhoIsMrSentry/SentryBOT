from __future__ import annotations

import base64
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

_PREVIEW_HTML = """<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>SentryBOT Display Preview</title>
  <style>
    body { margin: 0; background: #0c0f14; color: #e5ecf4; font-family: system-ui, sans-serif;
           display: flex; flex-direction: column; min-height: 100vh; align-items: center; justify-content: center; }
    .frame { max-width: 94vw; max-height: 82vh; object-fit: contain; border-radius: 10px;
             box-shadow: 0 12px 40px rgba(0,0,0,0.65); background: #141a24; }
    .meta { margin-top: 12px; font-size: 13px; color: #9fb0c7; max-width: 90vw; text-align: center; }
  </style>
</head>
<body>
  <img id="screen" class="frame" alt="SentryBOT Display" />
  <div id="meta" class="meta">Görsel bekleniyor...</div>
  <script>
    let lastId = "";
    async function poll() {
      try {
        const res = await fetch("/display/current");
        const data = await res.json();
        const cur = data && data.current;
        const img = document.getElementById("screen");
        const meta = document.getElementById("meta");
        if (cur && cur.image_id) {
          if (cur.image_id !== lastId) {
            lastId = cur.image_id;
            img.src = "/display/current/image?t=" + encodeURIComponent(cur.image_id);
          }
          meta.textContent = `[${cur.source}] ${cur.width}x${cur.height} — ${cur.prompt || cur.image_id}`;
        } else {
          lastId = "";
          img.removeAttribute("src");
          meta.textContent = "Ekran boş (henüz görsel gönderilmedi).";
        }
      } catch (e) {
        document.getElementById("meta").textContent = "Bağlantı bekleniyor...";
      }
    }
    poll();
    setInterval(poll, 2000);
  </script>
</body>
</html>
"""


class ShowImageRequest(BaseModel):
    image_b64: Optional[str] = Field(default=None)
    image_id: Optional[str] = Field(default=None, max_length=64)
    prompt: str = Field(default="", max_length=4000)
    source: str = Field(default="manual", max_length=64)
    mime_type: str = Field(default="image/png", max_length=64)


class GenerateDisplayRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    aspect_ratio: Optional[str] = Field(default=None, max_length=64)
    megapixels: Optional[float] = Field(default=None, ge=0.25, le=16.0)
    style: str = Field(default="", max_length=256)
    enhance_prompt: Optional[bool] = Field(default=None)
    seed: Optional[int] = Field(default=None, ge=0)
    wait: bool = Field(default=False)


def get_router(service: Any = None) -> APIRouter:
    router = APIRouter(prefix="/display", tags=["display"])

    def _svc() -> Any:
        if service is None:
            raise HTTPException(status_code=503, detail="display service unavailable")
        return service

    @router.get("/healthz")
    def healthz(probe_remote: bool = Query(default=False)) -> Dict[str, Any]:
        return _svc().health(probe_remote=probe_remote)

    @router.get("/status")
    def status() -> Dict[str, Any]:
        return _svc().status()

    @router.get("/current")
    def current() -> Dict[str, Any]:
        frame = _svc().sink.current_frame()
        return {"ok": True, "has_current": frame is not None, "current": frame.to_dict() if frame else None}

    @router.get("/current/image")
    def current_image() -> Response:
        res = _svc().sink.current_bytes()
        if res is None:
            raise HTTPException(status_code=404, detail="no image currently displayed")
        raw, mime = res
        return Response(content=raw, media_type=mime, headers={"Cache-Control": "no-store"})

    @router.get("/preview", response_class=HTMLResponse)
    def preview() -> HTMLResponse:
        return HTMLResponse(content=_PREVIEW_HTML)

    @router.post("/show")
    def show(payload: ShowImageRequest) -> Dict[str, Any]:
        svc = _svc()
        if payload.image_id:
            frame = svc.show_from_gallery(payload.image_id)
            if frame is None:
                raise HTTPException(status_code=404, detail="gallery image not found")
            return {"ok": True, "current": frame.to_dict()}
        if not payload.image_b64:
            raise HTTPException(status_code=400, detail="image_b64 or image_id is required")
        try:
            raw = base64.b64decode(payload.image_b64, validate=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"invalid image_b64: {exc}")
        frame = svc.show_image_bytes(
            raw,
            mime_type=payload.mime_type,
            prompt=payload.prompt,
            source=payload.source,
        )
        return {"ok": True, "current": frame.to_dict()}

    @router.post("/clear")
    def clear() -> Dict[str, Any]:
        _svc().clear()
        return {"ok": True}

    @router.post("/generate")
    def generate(payload: GenerateDisplayRequest) -> Dict[str, Any]:
        svc = _svc()
        try:
            job = svc.generate_async(
                payload.prompt,
                aspect_ratio=payload.aspect_ratio,
                megapixels=payload.megapixels,
                style=payload.style,
                enhance_prompt=payload.enhance_prompt,
                seed=payload.seed,
                wait=payload.wait,
            )
            return {"ok": True, "job": job.to_dict()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))

    @router.get("/jobs")
    def list_jobs(limit: int = Query(default=10, ge=1, le=32)) -> Dict[str, Any]:
        return {"ok": True, "jobs": _svc().list_jobs(limit=limit)}

    @router.get("/jobs/{job_id}")
    def get_job(job_id: str) -> Dict[str, Any]:
        job = _svc().get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return {"ok": True, "job": job.to_dict()}

    @router.post("/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> Dict[str, Any]:
        job = _svc().cancel_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return {"ok": True, "job": job.to_dict()}

    @router.get("/gallery")
    def gallery(limit: int = Query(default=20, ge=1, le=50)) -> Dict[str, Any]:
        return {"ok": True, "items": _svc().sink.list_gallery(limit=limit)}

    @router.get("/gallery/{image_id}/image")
    def gallery_image(image_id: str) -> Response:
        found = _svc().sink.get_gallery_bytes(image_id)
        if found is None:
            raise HTTPException(status_code=404, detail="gallery image not found")
        raw, mime, _ = found
        return Response(content=raw, media_type=mime)

    return router
