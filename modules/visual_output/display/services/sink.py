from __future__ import annotations

from dataclasses import dataclass, field
import io
import json
import logging
import os
from pathlib import Path
import re
import struct
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Protocol, Tuple
import uuid

logger = logging.getLogger("display.sink")

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")


@dataclass
class DisplayFrame:
    image_id: str
    mime_type: str = "image/png"
    width: int = 0
    height: int = 0
    prompt: str = ""
    source: str = "manual"
    created_at: float = field(default_factory=time.time)
    file_path: str = ""
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "image_id": self.image_id,
            "mime_type": self.mime_type,
            "width": self.width,
            "height": self.height,
            "prompt": self.prompt,
            "source": self.source,
            "created_at": self.created_at,
            "meta": dict(self.meta),
        }


class DisplaySink(Protocol):
    backend_name: str

    def show(self, image_bytes: bytes, *, mime_type: str = "image/png", prompt: str = "", source: str = "manual", meta: Optional[Dict[str, Any]] = None) -> DisplayFrame: ...

    def clear(self) -> None: ...

    def current_frame(self) -> Optional[DisplayFrame]: ...

    def current_bytes(self) -> Optional[Tuple[bytes, str]]: ...

    def status(self) -> Dict[str, Any]: ...


def _inspect_image_meta(raw: bytes, fallback_mime: str = "image/png") -> Tuple[int, int, str]:
    try:
        from PIL import Image  # type: ignore

        with Image.open(io.BytesIO(raw)) as img:
            fmt = str(img.format or "PNG").lower()
            return int(img.width), int(img.height), f"image/{fmt}"
    except Exception:
        pass
    if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", raw[16:24])
        return int(w), int(h), "image/png"
    return 0, 0, fallback_mime


def _fit_for_screen(raw: bytes, *, width: int, height: int, fit_mode: str, image_format: str) -> Tuple[bytes, str, int, int]:
    fmt = str(image_format or "png").strip().lower()
    if fmt == "jpg":
        fmt = "jpeg"
    if fmt not in {"png", "jpeg", "webp"}:
        fmt = "png"
    try:
        from PIL import Image  # type: ignore

        with Image.open(io.BytesIO(raw)) as img:
            work = img.convert("RGB") if fmt == "jpeg" else img.copy()
            if width > 0 and height > 0:
                if str(fit_mode or "contain").lower() == "cover":
                    scale = max(width / float(work.width), height / float(work.height))
                    nw = max(1, int(round(work.width * scale)))
                    nh = max(1, int(round(work.height * scale)))
                    work = work.resize((nw, nh), Image.Resampling.LANCZOS)
                    left = max(0, (nw - width) // 2)
                    top = max(0, (nh - height) // 2)
                    work = work.crop((left, top, left + width, top + height))
                else:
                    work.thumbnail((width, height), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            kwargs: Dict[str, Any] = {"quality": 90} if fmt in {"jpeg", "webp"} else {}
            work.save(buf, format=fmt.upper(), **kwargs)
            return buf.getvalue(), f"image/{fmt}", int(work.width), int(work.height)
    except Exception:
        w, h, mime = _inspect_image_meta(raw)
        return raw, mime, w, h


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


class VirtualDisplaySink:
    """Hardware-agnostic persistent gallery + current-frame sink for future robot screens."""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        c = dict(cfg or {})
        screen = c.get("screen", {}) if isinstance(c.get("screen"), dict) else {}
        self.backend_name = str(screen.get("backend", "virtual") or "virtual").strip().lower()
        self.target_width = max(0, int(screen.get("width", 0) or 0))
        self.target_height = max(0, int(screen.get("height", 0) or 0))
        self.fit_mode = str(screen.get("fit_mode", "contain") or "contain").strip().lower()
        self.image_format = str(screen.get("image_format", "png") or "png").strip().lower()
        self.storage_dir = Path(str(c.get("storage_dir", "data/display_gallery") or "data/display_gallery"))
        self.max_stored_images = max(1, int(c.get("max_stored_images", 20) or 20))
        self._lock = threading.RLock()
        self._current: Optional[DisplayFrame] = None
        self._subscribers: List[Callable[[Optional[DisplayFrame], bytes], None]] = []
        self._load_existing_current()

    def subscribe(self, cb: Callable[[Optional[DisplayFrame], bytes], None]) -> None:
        with self._lock:
            if cb not in self._subscribers:
                self._subscribers.append(cb)

    def _notify(self, frame: Optional[DisplayFrame], payload: bytes) -> None:
        with self._lock:
            subs = list(self._subscribers)
        for cb in subs:
            try:
                cb(frame, payload)
            except Exception as exc:
                logger.debug("Display subscriber callback failed: %s", exc)

    def _load_existing_current(self) -> None:
        meta_path = self.storage_dir / "current.json"
        if not meta_path.is_file():
            return
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            fp = Path(str(data.get("file_path") or ""))
            if fp.is_file():
                self._current = DisplayFrame(
                    image_id=str(data.get("image_id") or fp.stem),
                    mime_type=str(data.get("mime_type") or "image/png"),
                    width=int(data.get("width") or 0),
                    height=int(data.get("height") or 0),
                    prompt=str(data.get("prompt") or ""),
                    source=str(data.get("source") or "disk"),
                    created_at=float(data.get("created_at") or fp.stat().st_mtime),
                    file_path=str(fp),
                    meta=dict(data.get("meta") or {}),
                )
        except Exception as exc:
            logger.debug("Ignoring unreadable current display state: %s", exc)

    def show(
        self,
        image_bytes: bytes,
        *,
        mime_type: str = "image/png",
        prompt: str = "",
        source: str = "manual",
        meta: Optional[Dict[str, Any]] = None,
    ) -> DisplayFrame:
        if not image_bytes:
            raise ValueError("image_bytes must not be empty")
        if self.target_width > 0 and self.target_height > 0:
            fitted, out_mime, w, h = _fit_for_screen(
                image_bytes,
                width=self.target_width,
                height=self.target_height,
                fit_mode=self.fit_mode,
                image_format=self.image_format,
            )
        else:
            w, h, out_mime = _inspect_image_meta(image_bytes, fallback_mime=mime_type)
            fitted = image_bytes

        ext = out_mime.split("/", 1)[-1].replace("jpeg", "jpg")
        if ext not in {"png", "jpg", "webp"}:
            ext = "png"

        image_id = uuid.uuid4().hex[:12]
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        img_path = self.storage_dir / f"{image_id}.{ext}"
        meta_path = self.storage_dir / f"{image_id}.json"

        frame = DisplayFrame(
            image_id=image_id,
            mime_type=out_mime,
            width=w,
            height=h,
            prompt=str(prompt or ""),
            source=str(source or "manual"),
            created_at=time.time(),
            file_path=str(img_path),
            meta=dict(meta or {}),
        )
        record = {**frame.to_dict(), "file_path": str(img_path)}

        with self._lock:
            _atomic_write(img_path, fitted)
            _atomic_write(meta_path, json.dumps(record, ensure_ascii=False).encode("utf-8"))
            _atomic_write(self.storage_dir / "current.json", json.dumps(record, ensure_ascii=False).encode("utf-8"))
            self._current = frame
            self._prune_locked()

        self._notify(frame, fitted)
        return frame

    def _prune_locked(self) -> None:
        if not self.storage_dir.exists():
            return
        meta_files = [
            p for p in self.storage_dir.glob("*.json") if p.name != "current.json"
        ]
        if len(meta_files) <= self.max_stored_images:
            return
        meta_files.sort(key=lambda p: p.stat().st_mtime)
        active_id = self._current.image_id if self._current else ""
        to_remove = len(meta_files) - self.max_stored_images
        for mpath in meta_files:
            if to_remove <= 0:
                break
            if mpath.stem == active_id:
                continue
            for ext in ("png", "jpg", "webp"):
                cand = self.storage_dir / f"{mpath.stem}.{ext}"
                if cand.exists():
                    cand.unlink(missing_ok=True)
            mpath.unlink(missing_ok=True)
            to_remove -= 1

    def clear(self) -> None:
        with self._lock:
            self._current = None
            cur = self.storage_dir / "current.json"
            if cur.exists():
                cur.unlink(missing_ok=True)
        self._notify(None, b"")

    def current_frame(self) -> Optional[DisplayFrame]:
        with self._lock:
            return self._current

    def current_bytes(self) -> Optional[Tuple[bytes, str]]:
        with self._lock:
            frame = self._current
        if frame is None:
            return None
        fp = Path(frame.file_path)
        if not fp.is_file():
            return None
        return fp.read_bytes(), frame.mime_type

    def list_gallery(self, limit: int = 20) -> List[Dict[str, Any]]:
        if not self.storage_dir.exists():
            return []
        entries: List[Tuple[float, Dict[str, Any]]] = []
        for mpath in self.storage_dir.glob("*.json"):
            if mpath.name == "current.json":
                continue
            try:
                data = json.loads(mpath.read_text(encoding="utf-8"))
                entries.append((float(data.get("created_at") or mpath.stat().st_mtime), data))
            except Exception:
                continue
        entries.sort(key=lambda item: item[0], reverse=True)
        out: List[Dict[str, Any]] = []
        for _, item in entries[: max(1, limit)]:
            cleaned = dict(item)
            cleaned.pop("file_path", None)
            out.append(cleaned)
        return out

    def get_gallery_bytes(self, image_id: str) -> Optional[Tuple[bytes, str, Dict[str, Any]]]:
        clean = str(image_id or "").strip()
        if not _SAFE_ID_RE.match(clean):
            return None
        mpath = self.storage_dir / f"{clean}.json"
        if not mpath.is_file():
            return None
        try:
            data = json.loads(mpath.read_text(encoding="utf-8"))
            fp = Path(str(data.get("file_path") or ""))
            if not fp.is_file():
                return None
            return fp.read_bytes(), str(data.get("mime_type") or "image/png"), data
        except Exception:
            return None

    def status(self) -> Dict[str, Any]:
        with self._lock:
            cur = self._current.to_dict() if self._current else None
        return {
            "backend": self.backend_name,
            "hardware_attached": self.backend_name not in {"virtual", "web_kiosk"},
            "configured_resolution": (
                [self.target_width, self.target_height]
                if self.target_width > 0 and self.target_height > 0
                else None
            ),
            "fit_mode": self.fit_mode,
            "storage_dir": str(self.storage_dir),
            "has_current": cur is not None,
            "current": cur,
        }


def create_display_sink(cfg: Optional[Dict[str, Any]] = None) -> VirtualDisplaySink:
    """Factory for display sink backends; returns hardware-agnostic sink until physical panel driver is plugged."""
    return VirtualDisplaySink(cfg)
