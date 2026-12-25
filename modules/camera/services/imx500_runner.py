"""Hands what the AI camera recognised to the rest of the robot, with a number for everybody it follows."""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Callable, List, Optional, Tuple

from .imx500_reader import IMX500_AVAILABLE, IMX500_IMPORT_ERROR, Found, Imx500Config, Imx500Reader
from .onsensor_bus import OnSensorDetection, OnSensorEventBus, OnSensorSnapshot, get_default_bus
from .tracking import DetectionTracker

logger = logging.getLogger("camera.imx500_runner")


class Imx500Runner(Imx500Reader):
    def __init__(self, cfg: Imx500Config, bus: Optional[OnSensorEventBus] = None) -> None:
        super().__init__(cfg)
        self.bus = bus or get_default_bus()
        self.tracker = DetectionTracker(cfg.tracker_iou_threshold, cfg.tracker_max_missed)
        self.tracker.select(cfg.target_label, cfg.target_strategy)
        self._metadata_source: Optional[Any] = None
        self._unsubscribe: Optional[Callable[[], None]] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._running = False
        self._frame_id = 0
        self._last_publish_ts = 0.0
        self._last_error = ""
        self._lock = threading.RLock()
        self._bridged = False  # the camera runs in another process (capture_bridge.py), which reads for us
        self._bridge_reads = False

    @property
    def available(self) -> bool:
        if self._bridged:
            return bool(self.cfg.enabled and self._bridge_reads)
        return bool(self.cfg.enabled and IMX500_AVAILABLE and os.path.exists(self.cfg.model_path))

    @property
    def running(self) -> bool:
        with self._lock:
            return bool(self._running)

    @property
    def inference_rate(self) -> Optional[int]:
        if self.cfg.inference_rate is not None:
            return int(self.cfg.inference_rate)
        with self._lock:
            value = getattr(self._intrinsics, "inference_rate", None)
        return int(value) if value is not None else None

    def prepare(self) -> bool:
        with self._lock:
            if not self.available:
                return False
            if self._device is None:
                try:
                    self.open_device()
                except Exception as exc:  # an ordinary camera is on the cable
                    self._last_error = str(exc)
                    logger.warning("No AI camera: %s", exc)
                    return False
            return True

    def attach_camera(self, picam: Any, metadata_source: Optional[Any] = None) -> None:
        with self._lock:
            self._picam = picam
            self._metadata_source = metadata_source
            self._bridged = picam is None and getattr(metadata_source, "bridged", False) is True

    def start(self) -> bool:
        with self._lock:
            if self._running:
                return True
            if not self.cfg.enabled or (not self._bridged and (not self.prepare() or self._picam is None)):
                return False
            self._stop.clear()
            if self._metadata_source is not None and hasattr(self._metadata_source, "subscribe_metadata"):
                self._unsubscribe = self._metadata_source.subscribe_metadata(self._on_metadata)
                self._running = True
                return True
            self._thread = threading.Thread(target=self._metadata_loop, name="imx500-inference", daemon=True)
            self._thread.start()
            self._running = True
            return True

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            unsub = self._unsubscribe
            self._unsubscribe = None
            thread = self._thread
            self._thread = None
        if unsub is not None:
            try:
                unsub()
            except Exception:
                pass
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        with self._lock:
            self._running = False

    def select_target(self, label: str = "person", strategy: str = "largest", track_id: Optional[int] = None) -> dict[str, Any]:
        return self.tracker.select(label, strategy, track_id)

    def target(self) -> dict[str, Any]:
        target = self.tracker.target()
        return {"ok": target is not None, "selection": self.tracker.selection(), "target": target.to_dict() if target else None}

    def tracks(self) -> dict[str, Any]:
        tracks = self.tracker.tracks()
        return {"ok": True, "count": len(tracks), "tracks": tracks, "selection": self.tracker.selection()}

    def status(self) -> dict[str, Any]:
        with self._lock:
            frame_id = self._frame_id
            last_pub = self._last_publish_ts
            last_err = self._last_error
            running = bool(self._running)
            cam_num = self.camera_num
            inf_rate = self.inference_rate
            reason = self._status_reason()
        return {
            "enabled": bool(self.cfg.enabled),
            "available": self.available,
            "running": running,
            "reason": reason,
            "model_path": self.cfg.model_path,
            "model_exists": os.path.exists(self.cfg.model_path),
            "confidence": self.cfg.confidence,
            "inference_rate": inf_rate,
            "camera_num": cam_num,
            "frame_id": frame_id,
            "last_publish_age_s": max(0.0, time.time() - last_pub) if last_pub else None,
            "last_error": last_err,
            "import_error": IMX500_IMPORT_ERROR,
            "tracking": self.target(),
        }

    def _status_reason(self) -> str:
        if not self.cfg.enabled:
            return "disabled"
        if self._bridged:
            return "running" if self._bridge_reads else ("not_an_ai_camera" if self._last_error else "starting")
        if not IMX500_AVAILABLE:
            return "library_unavailable"
        if not os.path.exists(self.cfg.model_path):
            return "model_missing"
        if self.running:
            return "running"
        if self._picam is None:
            return "camera_not_attached"
        return "ready"

    def _frame_size(self) -> Tuple[int, int]:
        return tuple(self._metadata_source.cfg.size) if self._bridged else super()._frame_size()

    def _metadata_loop(self) -> None:
        while not self._stop.is_set():
            try:
                metadata = self._picam.capture_metadata()
                self._on_metadata(dict(metadata or {}))
            except Exception as exc:
                self._last_error = str(exc)
                logger.debug("IMX500 metadata capture failed: %s", exc)
            time.sleep(0.01)

    def _on_metadata(self, metadata: dict[str, Any]) -> None:
        if "imx500_error" in metadata:  # the first word of the camera bridge
            with self._lock:
                self._last_error = str(metadata["imx500_error"])
                self._bridge_reads = not self._last_error
            return
        now = time.time()
        with self._lock:
            if now - self._last_publish_ts < max(0.01, float(self.cfg.publish_interval_s)):
                return
        try:
            found = metadata["found"] if "found" in metadata else self.read(metadata)
            if found is None:
                return
            snapshot = self._followed(found)
            with self._lock:
                self._last_publish_ts = now
                self._last_error = ""
            self.bus.publish(snapshot)
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
            logger.debug("IMX500 inference failed: %s", exc)

    def _followed(self, found: List[Found]) -> OnSensorSnapshot:
        width, height = self._frame_size()
        tracked = self.tracker.update([
            OnSensorDetection(class_id=class_id, label=label, score=score, bbox_xyxy_norm=tuple(box))
            for class_id, label, score, box in found
        ])
        target = self.tracker.target()
        with self._lock:
            self._frame_id += 1
            frame_id = self._frame_id
        return OnSensorSnapshot(
            ts=time.time(),
            frame_id=frame_id,
            width=width,
            height=height,
            detections=tracked,
            backend="imx500",
            target_track_id=target.track_id if target else None,
            target_label=target.label if target else "",
        )


__all__ = ["Imx500Config", "Imx500Runner", "IMX500_AVAILABLE", "IMX500_IMPORT_ERROR"]
