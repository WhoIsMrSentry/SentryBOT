"""The web addresses of the painter: a job is ordered, looked at and fetched."""
from __future__ import annotations

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from .config import RuntimeConfig
from .engine import ImageJob, RemoteImageEngine, transform_image_for_target
from .models import GenerateRequest, JobStatusResponse


class Pictures:
    def __init__(self, settings: Dict[str, Any], *, engine: Optional[RemoteImageEngine] = None) -> None:
        self._cfg = RuntimeConfig(ollama_base_url=settings["ollama_url"].rstrip("/"), **{k: v for k, v in settings["pictures"].items() if k != "enabled"})
        self._engine = engine or RemoteImageEngine(self._cfg)
        self.router = APIRouter(prefix="/image", tags=["pictures"])
        self.router.add_api_route("/generate", self.order, methods=["POST"])
        self.router.add_api_route("/jobs", self.jobs, methods=["GET"])
        self.router.add_api_route("/jobs/{job_id}", self.job, methods=["GET"])
        self.router.add_api_route("/jobs/{job_id}/image", self.picture, methods=["GET"])
        self.router.add_api_route("/jobs/{job_id}/cancel", self.cancel, methods=["POST"])
        self.router.add_api_route("/free", self.free, methods=["POST"])

    async def close(self) -> None:
        self._engine.shutdown()

    @staticmethod
    def _found(job: Optional[ImageJob]) -> ImageJob:
        if job is None:
            raise HTTPException(404, "job not found")
        return job

    def order(self, request: GenerateRequest) -> JobStatusResponse:
        job = self._engine.submit(request)
        if request.wait:
            job.done_event.wait(timeout=self._cfg.comfy_job_timeout_s + 10.0)
        return job.to_response()

    def jobs(self, limit: int = Query(10, ge=1, le=50)) -> Dict[str, Any]:
        return {"ok": True, "jobs": self._engine.list_jobs(limit=limit)}

    def job(self, job_id: str) -> JobStatusResponse:
        return self._found(self._engine.get_job(job_id)).to_response()

    def cancel(self, job_id: str) -> JobStatusResponse:
        return self._found(self._engine.cancel_job(job_id)).to_response()

    def picture(
        self,
        job_id: str,
        max_width: Optional[int] = Query(None, ge=32, le=7680),
        max_height: Optional[int] = Query(None, ge=32, le=4320),
        format: Literal["png", "jpeg", "jpg", "webp"] = "png",
        fit: Literal["contain", "cover"] = "contain",
    ) -> Response:
        job = self._found(self._engine.get_job(job_id))
        if not job.image_bytes:
            raise HTTPException(409, f"image not ready (status={job.status})")
        picture, mime, width, height = transform_image_for_target(
            job.image_bytes,
            max_width=max_width or job.request.target_width,
            max_height=max_height or job.request.target_height,
            output_format=format,
            fit_mode=fit,
        )
        return Response(picture, media_type=mime, headers={"X-Image-Width": str(width), "X-Image-Height": str(height)})

    def free(self) -> Dict[str, Any]:
        return {"ok": self._engine.comfy.free_memory(unload_models=True, free_memory=True)}

    def health(self) -> Dict[str, Any]:
        painter = self._engine.comfy.health()
        return {"ready": bool(painter.get("reachable")), "comfyui": painter}
