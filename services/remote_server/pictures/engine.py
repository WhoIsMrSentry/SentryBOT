from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import io
import logging
from pathlib import Path
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

from .comfy_client import ComfyUIClient
from .config import RuntimeConfig
from .gpu_coordinator import GpuCoordinator
from .models import GenerateRequest, JobStatusResponse
from .workflow import build_minimax_h3_api_workflow, infer_aspect_ratio

logger = logging.getLogger("remote_server.engine")


@dataclass
class ImageJob:
    job_id: str
    request: GenerateRequest
    status: str = "queued"
    progress: float = 0.0
    stage: str = "queued"
    prompt_raw: str = ""
    prompt_used: str = ""
    aspect_ratio: str = ""
    megapixels: float = 4.0
    seed: int = 0
    width: int = 0
    height: int = 0
    comfy_prompt_id: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    finished_at: float = 0.0
    error: str = ""
    image_bytes: bytes = b""
    mime_type: str = "image/png"
    cancelled: bool = False
    meta: Dict[str, Any] = field(default_factory=dict)
    done_event: threading.Event = field(default_factory=threading.Event)

    def to_response(self) -> JobStatusResponse:
        dur = 0.0
        if self.started_at > 0.0:
            end = self.finished_at if self.finished_at > 0.0 else time.time()
            dur = round(max(0.0, end - self.started_at), 2)
        return JobStatusResponse(
            ok=self.status != "failed",
            job_id=self.job_id,
            status=self.status,
            progress=round(float(self.progress), 3),
            stage=self.stage,
            prompt_raw=self.prompt_raw,
            prompt_used=self.prompt_used,
            aspect_ratio=self.aspect_ratio,
            megapixels=self.megapixels,
            seed=self.seed,
            width=self.width,
            height=self.height,
            comfy_prompt_id=self.comfy_prompt_id,
            duration_s=dur,
            error=self.error,
            has_image=bool(self.image_bytes),
            image_bytes=len(self.image_bytes),
            mime_type=self.mime_type,
            meta=dict(self.meta),
        )


def transform_image_for_target(
    raw_bytes: bytes,
    *,
    max_width: Optional[int] = None,
    max_height: Optional[int] = None,
    output_format: str = "png",
    fit_mode: str = "contain",
) -> Tuple[bytes, str, int, int]:
    """Resize/convert high-res image on demand without altering stored original bytes."""
    fmt = str(output_format or "png").strip().lower()
    if fmt == "jpg":
        fmt = "jpeg"
    if fmt not in {"png", "jpeg", "webp"}:
        fmt = "png"

    with Image.open(io.BytesIO(raw_bytes)) as img:
        orig_w, orig_h = img.size
        needs_resize = (max_width and max_width > 0) or (max_height and max_height > 0)
        if not needs_resize and fmt == "png":
            return raw_bytes, "image/png", orig_w, orig_h

        work = img.convert("RGB") if fmt == "jpeg" else img.copy()
        if needs_resize:
            tw = int(max_width) if max_width and max_width > 0 else orig_w
            th = int(max_height) if max_height and max_height > 0 else orig_h
            mode = str(fit_mode or "contain").strip().lower()
            if mode == "cover":
                scale = max(tw / float(orig_w), th / float(orig_h))
                new_w = max(1, int(round(orig_w * scale)))
                new_h = max(1, int(round(orig_h * scale)))
                work = work.resize((new_w, new_h), Image.Resampling.LANCZOS)
                left = max(0, (new_w - tw) // 2)
                top = max(0, (new_h - th) // 2)
                work = work.crop((left, top, left + tw, top + th))
            else:
                work.thumbnail((tw, th), Image.Resampling.LANCZOS)

        out_w, out_h = work.size
        buf = io.BytesIO()
        save_kwargs: Dict[str, Any] = {}
        if fmt == "jpeg":
            save_kwargs = {"quality": 90, "optimize": True}
        elif fmt == "webp":
            save_kwargs = {"quality": 90}
        work.save(buf, format=fmt.upper(), **save_kwargs)
        return buf.getvalue(), f"image/{fmt}", out_w, out_h


class RemoteImageEngine:
    """Manages async MiniMax H3 generation jobs and GPU coordination."""

    def __init__(
        self,
        cfg: RuntimeConfig,
        *,
        comfy_client: Optional[ComfyUIClient] = None,
        gpu_coordinator: Optional[GpuCoordinator] = None,
    ) -> None:
        self.cfg = cfg
        self.comfy = comfy_client or ComfyUIClient(cfg)
        self.gpu = gpu_coordinator or GpuCoordinator(cfg)
        self._lock = threading.RLock()
        self._jobs: "OrderedDict[str, ImageJob]" = OrderedDict()
        # Single worker enforces sequential 8 GB VRAM usage with Ollama handoff.
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="remote-image")
        self._client_id = f"sentrybot-{uuid.uuid4().hex[:8]}"

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def submit(self, req: GenerateRequest) -> ImageJob:
        aspect = infer_aspect_ratio(
            req.aspect_ratio,
            req.target_width,
            req.target_height,
            fallback=self.cfg.default_aspect_ratio,
        )
        mp = float(req.megapixels if req.megapixels is not None else self.cfg.default_megapixels)
        job_id = uuid.uuid4().hex[:12]
        job = ImageJob(
            job_id=job_id,
            request=req,
            prompt_raw=req.prompt.strip(),
            aspect_ratio=aspect,
            megapixels=mp,
        )
        with self._lock:
            self._jobs[job_id] = job
            while len(self._jobs) > max(4, int(self.cfg.max_jobs_history)):
                _, dropped = self._jobs.popitem(last=False)
                dropped.done_event.set()
        self._executor.submit(self._run_job, job)
        return job

    def get_job(self, job_id: str) -> Optional[ImageJob]:
        with self._lock:
            return self._jobs.get(str(job_id or "").strip())

    def list_jobs(self, limit: int = 20) -> List[JobStatusResponse]:
        with self._lock:
            items = list(self._jobs.values())
        return [job.to_response() for job in reversed(items[-max(1, limit) :])]

    def cancel_job(self, job_id: str) -> Optional[ImageJob]:
        job = self.get_job(job_id)
        if job is None:
            return None
        job.cancelled = True
        if job.status in {"queued", "preparing_prompt", "unloading_ollama", "generating"}:
            if job.comfy_prompt_id:
                self.comfy.interrupt(job.comfy_prompt_id)
            job.status = "cancelled"
            job.stage = "cancelled"
            job.error = "cancelled_by_client"
            job.finished_at = time.time()
            job.done_event.set()
        return job

    def _update_job(self, job: ImageJob, *, status: Optional[str] = None, progress: Optional[float] = None, stage: Optional[str] = None) -> None:
        if status is not None:
            job.status = status
        if progress is not None:
            job.progress = float(progress)
        if stage is not None:
            job.stage = stage

    def _run_job(self, job: ImageJob) -> None:
        if job.cancelled:
            job.done_event.set()
            return
        job.started_at = time.time()
        try:
            with self.gpu.gpu_lock:
                self._execute_locked(job)
        except Exception as exc:
            if job.cancelled:
                self._update_job(job, status="cancelled", stage="cancelled")
                job.error = "cancelled_by_client"
            else:
                logger.warning("Image job %s failed: %s", job.job_id, exc)
                self._update_job(job, status="failed", stage="failed")
                job.error = str(exc)
        finally:
            if self.cfg.free_comfy_after_gen and job.comfy_prompt_id:
                self.comfy.free_memory(unload_models=True, free_memory=True)
            if job.finished_at <= 0.0:
                job.finished_at = time.time()
            job.done_event.set()

    def _execute_locked(self, job: ImageJob) -> None:
        req = job.request
        enhance = self.cfg.enhance_prompt if req.enhance_prompt is None else bool(req.enhance_prompt)
        if enhance:
            self._update_job(job, status="preparing_prompt", progress=0.08, stage="expanding_prompt")
            job.prompt_used = self.gpu.expand_prompt(
                job.prompt_raw,
                style=str(req.style or "").strip(),
                aspect_ratio=job.aspect_ratio,
            )
        else:
            style = str(req.style or "").strip()
            job.prompt_used = f"{job.prompt_raw}. {style}".strip(" .") if style else job.prompt_raw

        if job.cancelled:
            return

        self._update_job(job, status="unloading_ollama", progress=0.14, stage="releasing_vram")
        unloaded = self.gpu.unload_ollama_models()
        if unloaded:
            job.meta["unloaded_ollama_models"] = unloaded

        graph, used_seed = build_minimax_h3_api_workflow(
            self.cfg,
            prompt_text=job.prompt_used,
            aspect_ratio=job.aspect_ratio,
            megapixels=job.megapixels,
            seed=req.seed,
            steps=req.steps,
        )
        job.seed = used_seed

        self._update_job(job, status="generating", progress=0.18, stage="submitting_to_comfy")
        prompt_uuid = str(uuid.uuid4())
        job.comfy_prompt_id = self.comfy.queue_prompt(graph, client_id=self._client_id, prompt_id=prompt_uuid)

        images = self.comfy.wait_for_images(
            job.comfy_prompt_id,
            cancel_check=lambda: job.cancelled,
            progress_cb=lambda pct, st: self._update_job(job, progress=pct, stage=st),
        )
        raw_bytes = images[0]["bytes"]
        job.meta["comfy_filename"] = images[0].get("filename", "")

        with Image.open(io.BytesIO(raw_bytes)) as im:
            job.width, job.height = im.size
        job.image_bytes = raw_bytes
        job.mime_type = "image/png"
        self._persist_optional_cache(job)
        self._update_job(job, status="ready", progress=1.0, stage="ready")

    def _persist_optional_cache(self, job: ImageJob) -> None:
        if not self.cfg.output_cache_dir or not job.image_bytes:
            return
        try:
            out_dir = Path(self.cfg.output_cache_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            target = out_dir / f"{job.job_id}.png"
            target.write_bytes(job.image_bytes)
            job.meta["cached_path"] = str(target)
        except Exception as exc:
            logger.debug("Failed to cache output image for %s: %s", job.job_id, exc)
