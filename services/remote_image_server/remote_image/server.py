from __future__ import annotations

from contextlib import asynccontextmanager
import hmac
import logging
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import Response

from .config import RuntimeConfig, load_runtime_config
from .engine import RemoteImageEngine, transform_image_for_target
from .models import GenerateRequest

logger = logging.getLogger("remote_image_server")
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")


def _vram_summary() -> Dict[str, Any]:
    try:
        import torch  # type: ignore

        if not torch.cuda.is_available():
            return {"available": False, "reason": "cuda_unavailable"}
        free_b, total_b = torch.cuda.mem_get_info()
        used_b = max(0, int(total_b) - int(free_b))
        return {
            "available": True,
            "free_mb": round(int(free_b) / (1024 * 1024), 1),
            "used_mb": round(used_b / (1024 * 1024), 1),
            "total_mb": round(int(total_b) / (1024 * 1024), 1),
        }
    except Exception as exc:
        return {"available": False, "reason": str(exc)}


def create_app(
    runtime_cfg: Optional[RuntimeConfig] = None,
    *,
    engine: Optional[RemoteImageEngine] = None,
) -> FastAPI:
    cfg = runtime_cfg or load_runtime_config()
    svc = engine or RemoteImageEngine(cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        svc.shutdown()

    app = FastAPI(title="SentryBOT Remote Image Generation Server", version="0.1.0", lifespan=lifespan)

    def _require_auth(x_auth_token: Optional[str], authorization: Optional[str]) -> None:
        expected = str(cfg.auth_token or "").strip()
        if not expected:
            return
        bearer = ""
        if authorization and str(authorization).lower().startswith("bearer "):
            bearer = str(authorization)[7:].strip()
        provided = str(x_auth_token or "").strip() or bearer
        if not provided or not hmac.compare_digest(expected, provided):
            raise HTTPException(status_code=401, detail="invalid auth token")

    @app.get("/healthz")
    def healthz() -> Dict[str, Any]:
        comfy_st = svc.comfy.health()
        ollama_st = svc.gpu.ollama_health()
        jobs = svc.list_jobs(limit=10)
        active = sum(1 for j in jobs if j.status in {"queued", "preparing_prompt", "unloading_ollama", "generating"})
        return {
            "ok": True,
            "ready": bool(comfy_st.get("reachable")),
            "auth_enabled": bool(cfg.auth_token),
            "vram": _vram_summary(),
            "comfyui": comfy_st,
            "ollama": ollama_st,
            "active_jobs": active,
            "config": {
                "default_aspect_ratio": cfg.default_aspect_ratio,
                "default_megapixels": cfg.default_megapixels,
                "default_steps": cfg.default_steps,
                "enhance_prompt": cfg.enhance_prompt,
                "unload_ollama_before_gen": cfg.unload_ollama_before_gen,
                "free_comfy_after_gen": cfg.free_comfy_after_gen,
            },
        }

    @app.post("/image/generate")
    def generate(
        req: GenerateRequest,
        x_auth_token: Optional[str] = Header(default=None),
        authorization: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        _require_auth(x_auth_token, authorization)
        job = svc.submit(req)
        if req.wait:
            job.done_event.wait(timeout=float(cfg.comfy_job_timeout_s) + 10.0)
        return job.to_response().model_dump()

    @app.get("/image/jobs")
    def list_jobs(
        limit: int = Query(default=10, ge=1, le=50),
        x_auth_token: Optional[str] = Header(default=None),
        authorization: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        _require_auth(x_auth_token, authorization)
        return {"ok": True, "jobs": [j.model_dump() for j in svc.list_jobs(limit=limit)]}

    @app.get("/image/jobs/{job_id}")
    def get_job(
        job_id: str,
        x_auth_token: Optional[str] = Header(default=None),
        authorization: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        _require_auth(x_auth_token, authorization)
        job = svc.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job.to_response().model_dump()

    @app.get("/image/jobs/{job_id}/image")
    def get_job_image(
        job_id: str,
        max_width: Optional[int] = Query(default=None, ge=32, le=7680),
        max_height: Optional[int] = Query(default=None, ge=32, le=4320),
        format: str = Query(default="png"),
        fit: str = Query(default="contain"),
        x_auth_token: Optional[str] = Header(default=None),
        authorization: Optional[str] = Header(default=None),
    ) -> Response:
        _require_auth(x_auth_token, authorization)
        job = svc.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        if not job.image_bytes:
            raise HTTPException(status_code=409, detail=f"image not ready (status={job.status})")
        tw = max_width if max_width is not None else job.request.target_width
        th = max_height if max_height is not None else job.request.target_height
        payload, mime, w, h = transform_image_for_target(
            job.image_bytes,
            max_width=tw,
            max_height=th,
            output_format=format,
            fit_mode=fit,
        )
        return Response(
            content=payload,
            media_type=mime,
            headers={
                "X-Image-Width": str(w),
                "X-Image-Height": str(h),
                "X-Job-Id": job.job_id,
            },
        )

    @app.post("/image/jobs/{job_id}/cancel")
    def cancel_job(
        job_id: str,
        x_auth_token: Optional[str] = Header(default=None),
        authorization: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        _require_auth(x_auth_token, authorization)
        job = svc.cancel_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job.to_response().model_dump()

    @app.post("/image/free")
    def free_vram(
        x_auth_token: Optional[str] = Header(default=None),
        authorization: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        _require_auth(x_auth_token, authorization)
        ok = svc.comfy.free_memory(unload_models=True, free_memory=True)
        return {"ok": ok}

    return app


def run_app() -> None:
    import uvicorn

    cfg = load_runtime_config()
    public_bind = str(cfg.host).strip().lower() in {"0.0.0.0", "::", "[::]"}
    if public_bind and not str(cfg.auth_token or "").strip():
        raise RuntimeError(
            "IMG_AUTH_TOKEN or SENTRYBOT_IMAGE_GEN_AUTH_TOKEN is required when remote_image binds to a public interface"
        )
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port)
