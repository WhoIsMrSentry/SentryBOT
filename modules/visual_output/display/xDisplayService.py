from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional
import uuid

from .config_loader import load_config
from .services.remote_client import RemoteImageGenClient
from .services.sink import DisplayFrame, VirtualDisplaySink, create_display_sink

logger = logging.getLogger("display.service")


@dataclass
class DisplayGenerationJob:
    job_id: str
    prompt: str
    aspect_ratio: str = ""
    megapixels: float = 4.0
    style: str = ""
    status: str = "queued"
    progress: float = 0.0
    stage: str = "queued"
    remote_job_id: str = ""
    image_id: str = ""
    width: int = 0
    height: int = 0
    error: str = ""
    created_at: float = field(default_factory=time.time)
    finished_at: float = 0.0
    cancelled: bool = False
    done_event: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "prompt": self.prompt,
            "aspect_ratio": self.aspect_ratio,
            "megapixels": self.megapixels,
            "style": self.style,
            "status": self.status,
            "progress": round(float(self.progress), 3),
            "stage": self.stage,
            "remote_job_id": self.remote_job_id,
            "image_id": self.image_id,
            "width": self.width,
            "height": self.height,
            "error": self.error,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
        }


class DisplayService:
    """Coordinates robot screen display sink and async PC ComfyUI image generation."""

    def __init__(
        self,
        cfg: Optional[Dict[str, Any]] = None,
        *,
        state_store: Any = None,
        sink: Optional[VirtualDisplaySink] = None,
        remote_client: Optional[RemoteImageGenClient] = None,
        on_image_ready: Optional[Callable[[DisplayFrame, DisplayGenerationJob], None]] = None,
        on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> None:
        self.cfg = cfg if cfg is not None else load_config()
        self.enabled = bool(self.cfg.get("enabled", True))
        self.state_store = state_store
        self.sink = sink or create_display_sink(self.cfg)
        remote_cfg = self.cfg.get("remote_image_gen", {}) if isinstance(self.cfg.get("remote_image_gen"), dict) else {}
        self.remote_cfg = dict(remote_cfg)
        self.remote = remote_client or RemoteImageGenClient(remote_cfg)
        self._on_image_ready = on_image_ready
        self._on_event = on_event

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._jobs: "OrderedDict[str, DisplayGenerationJob]" = OrderedDict()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="display-gen")

    def start(self) -> None:
        logger.info("DisplayService started (backend=%s, remote=%s)", self.sink.backend_name, self.remote.enabled)

    def stop(self) -> None:
        self._stop_event.set()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def close(self) -> None:
        self.stop()

    def attach_callbacks(
        self,
        *,
        state_store: Any = None,
        on_image_ready: Optional[Callable[[DisplayFrame, DisplayGenerationJob], None]] = None,
        on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> None:
        if state_store is not None:
            self.state_store = state_store
        if on_image_ready is not None:
            self._on_image_ready = on_image_ready
        if on_event is not None:
            self._on_event = on_event

    def _emit_event(self, event_type: str, data: Dict[str, Any]) -> None:
        if callable(self._on_event):
            try:
                self._on_event(event_type, data)
            except Exception as exc:
                logger.debug("Display event hook failed: %s", exc)
        if self.state_store is not None and hasattr(self.state_store, "set"):
            try:
                self.state_store.set("display_state", {"event": event_type, **data})
            except Exception:
                pass

    def show_image_bytes(
        self,
        image_bytes: bytes,
        *,
        mime_type: str = "image/png",
        prompt: str = "",
        source: str = "manual",
        meta: Optional[Dict[str, Any]] = None,
    ) -> DisplayFrame:
        frame = self.sink.show(
            image_bytes,
            mime_type=mime_type,
            prompt=prompt,
            source=source,
            meta=meta,
        )
        self._emit_event("display.updated", frame.to_dict())
        return frame

    def show_from_gallery(self, image_id: str) -> Optional[DisplayFrame]:
        found = self.sink.get_gallery_bytes(image_id)
        if found is None:
            return None
        raw, mime, meta = found
        return self.show_image_bytes(
            raw,
            mime_type=mime,
            prompt=str(meta.get("prompt") or ""),
            source=f"gallery:{image_id}",
            meta=dict(meta.get("meta") or {}),
        )

    def clear(self) -> None:
        self.sink.clear()
        self._emit_event("display.cleared", {})

    def status(self) -> Dict[str, Any]:
        with self._lock:
            jobs = [j.to_dict() for j in list(self._jobs.values())[-5:]]
        active = sum(1 for j in jobs if j["status"] in {"queued", "preparing_prompt", "unloading_ollama", "generating", "downloading"})
        return {
            "ok": self.enabled,
            "enabled": self.enabled,
            "remote_image_gen": {
                "enabled": self.remote.enabled,
                "endpoint": self.remote.endpoint,
                "default_aspect_ratio": str(self.remote_cfg.get("default_aspect_ratio", "16:9 (Widescreen)")),
                "default_megapixels": float(self.remote_cfg.get("default_megapixels", 4.0) or 4.0),
                "speak_on_ready": bool(self.remote_cfg.get("speak_on_ready", True)),
            },
            "sink": self.sink.status(),
            "active_jobs": active,
            "recent_jobs": list(reversed(jobs)),
        }

    def health(self, *, probe_remote: bool = True) -> Dict[str, Any]:
        st = self.status()
        remote_health = self.remote.health() if probe_remote else {"enabled": self.remote.enabled}
        return {
            "ok": self.enabled,
            "enabled": self.enabled,
            "backend": self.sink.backend_name,
            "remote_image_gen": remote_health,
            "has_current": st["sink"]["has_current"],
        }

    def generate_async(
        self,
        prompt: str,
        *,
        aspect_ratio: Optional[str] = None,
        megapixels: Optional[float] = None,
        style: str = "",
        enhance_prompt: Optional[bool] = None,
        seed: Optional[int] = None,
        wait: bool = False,
    ) -> DisplayGenerationJob:
        cleaned = str(prompt or "").strip()
        if not cleaned:
            raise ValueError("prompt must not be empty")
        if not self.enabled:
            raise RuntimeError("display module is disabled")
        if not self.remote.enabled:
            raise RuntimeError("no server paints pictures: set remote_server.url and pictures in config/agent.yaml")

        chosen_ratio = str(aspect_ratio or self.remote_cfg.get("default_aspect_ratio", "16:9 (Widescreen)")).strip()
        chosen_mp = float(megapixels if megapixels is not None else self.remote_cfg.get("default_megapixels", 4.0))
        chosen_enhance = (
            bool(self.remote_cfg.get("enhance_prompt", True))
            if enhance_prompt is None
            else bool(enhance_prompt)
        )
        steps = int(self.remote_cfg.get("steps", 6) or 6)

        job = DisplayGenerationJob(
            job_id=uuid.uuid4().hex[:12],
            prompt=cleaned,
            aspect_ratio=chosen_ratio,
            megapixels=chosen_mp,
            style=str(style or "").strip(),
        )
        with self._lock:
            self._jobs[job.job_id] = job
            while len(self._jobs) > 32:
                _, dropped = self._jobs.popitem(last=False)
                dropped.done_event.set()

        self._executor.submit(self._run_generation_job, job, chosen_enhance, seed, steps)
        if wait:
            job.done_event.wait(timeout=self.remote.max_wait_s + 10.0)
        return job

    def get_job(self, job_id: str) -> Optional[DisplayGenerationJob]:
        with self._lock:
            return self._jobs.get(str(job_id or "").strip())

    def list_jobs(self, limit: int = 10) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._jobs.values())
        return [j.to_dict() for j in reversed(items[-max(1, limit) :])]

    def cancel_job(self, job_id: str) -> Optional[DisplayGenerationJob]:
        job = self.get_job(job_id)
        if job is None:
            return None
        job.cancelled = True
        if job.remote_job_id:
            self.remote.cancel_job(job.remote_job_id)
        if job.status in {"queued", "preparing_prompt", "unloading_ollama", "generating", "downloading"}:
            job.status = "cancelled"
            job.stage = "cancelled"
            job.error = "cancelled"
            job.finished_at = time.time()
            job.done_event.set()
        return job

    def _run_generation_job(
        self,
        job: DisplayGenerationJob,
        enhance_prompt: bool,
        seed: Optional[int],
        steps: int,
    ) -> None:
        try:
            self._emit_event("display.generating", {"job_id": job.job_id, "prompt": job.prompt})
            tw = self.sink.target_width if self.sink.target_width > 0 else None
            th = self.sink.target_height if self.sink.target_height > 0 else None
            submitted = self.remote.submit_generate(
                prompt=job.prompt,
                aspect_ratio=job.aspect_ratio,
                megapixels=job.megapixels,
                style=job.style,
                enhance_prompt=enhance_prompt,
                seed=seed,
                steps=steps,
                target_width=tw,
                target_height=th,
            )
            job.remote_job_id = str(submitted.get("job_id") or "")
            if not job.remote_job_id:
                raise RuntimeError("remote server did not return job_id")

            deadline = time.monotonic() + self.remote.max_wait_s
            last_data = submitted
            while time.monotonic() < deadline:
                if self._stop_event.is_set() or job.cancelled:
                    raise RuntimeError("cancelled")
                last_data = self.remote.get_job(job.remote_job_id)
                job.status = str(last_data.get("status") or "generating")
                job.stage = str(last_data.get("stage") or job.status)
                job.progress = float(last_data.get("progress") or 0.0)
                if job.status == "ready":
                    break
                if job.status in {"failed", "cancelled"}:
                    raise RuntimeError(str(last_data.get("error") or f"remote_{job.status}"))
                time.sleep(self.remote.poll_interval_s)

            if job.status != "ready":
                raise TimeoutError(f"display image generation timed out after {self.remote.max_wait_s:.0f}s")

            job.stage = "downloading"
            job.progress = 0.95
            img_bytes, mime = self.remote.download_image(
                job.remote_job_id,
                max_width=tw,
                max_height=th,
                image_format=self.sink.image_format,
                fit=self.sink.fit_mode,
            )
            frame = self.show_image_bytes(
                img_bytes,
                mime_type=mime,
                prompt=str(last_data.get("prompt_used") or job.prompt),
                source="comfyui",
                meta={
                    "local_job_id": job.job_id,
                    "remote_job_id": job.remote_job_id,
                    "seed": last_data.get("seed"),
                    "aspect_ratio": last_data.get("aspect_ratio") or job.aspect_ratio,
                    "duration_s": last_data.get("duration_s"),
                },
            )
            job.image_id = frame.image_id
            job.width = frame.width
            job.height = frame.height
            job.status = "ready"
            job.stage = "ready"
            job.progress = 1.0
            job.finished_at = time.time()
            if callable(self._on_image_ready):
                try:
                    self._on_image_ready(frame, job)
                except Exception as exc:
                    logger.debug("on_image_ready callback failed: %s", exc)
        except Exception as exc:
            if job.cancelled:
                job.status = "cancelled"
                job.stage = "cancelled"
                job.error = "cancelled"
            else:
                logger.warning("Display generation job %s failed: %s", job.job_id, exc)
                job.status = "failed"
                job.stage = "failed"
                job.error = str(exc)
                self._emit_event("display.failed", {"job_id": job.job_id, "error": job.error})
            job.finished_at = time.time()
        finally:
            job.done_event.set()


xDisplayService = DisplayService


def _include_display(app: Any, cfg: Dict[str, Any]) -> Dict[str, Any]:
    from .api.router import get_router

    raw_cfg = cfg.get("display") if isinstance(cfg.get("display"), dict) else None
    svc = DisplayService(load_config(overrides=raw_cfg))
    app.include_router(get_router(svc))
    return {"display": svc}


def create_app(cfg: Optional[Dict[str, Any]] = None) -> Any:
    from contextlib import asynccontextmanager
    from fastapi import FastAPI
    from .api.router import get_router

    svc = DisplayService(cfg or load_config())

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        svc.start()
        yield
        svc.stop()

    app = FastAPI(title="SentryBOT Display Service", lifespan=lifespan)
    app.include_router(get_router(svc))
    return app
