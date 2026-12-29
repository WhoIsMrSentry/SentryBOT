from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from .frame_tools import Pace, apply_frame_flip, from_picamera

logger = logging.getLogger("camera.capture_loops")


class CaptureLoopsMixin:
    """Capture loops for a camera in this process: Picamera2 and OpenCV. The bridge has its own."""

    cfg: Any
    pub: Any
    _stop: threading.Event
    _picam: Optional[Any]
    _cv2_cap: Optional[Any]
    _last_error: str
    _listeners_lock: threading.RLock
    _metadata_listeners: List[Any]
    _effective_fps: Callable[[], int]

    def _notify_metadata(self, metadata: Dict[str, Any]) -> None:
        with self._listeners_lock:
            listeners = list(self._metadata_listeners)
        for listener in listeners:
            try:
                listener(metadata)
            except Exception as exc:
                logger.debug("camera metadata listener failed: %s", exc)

    def _capture_loop(self) -> None:
        assert self._picam is not None
        while not self._stop.is_set():
            request = None
            try:
                request = self._picam.capture_request()
                metadata = dict(request.get_metadata() or {})
                frame = request.make_array("main")
                self._notify_metadata(metadata)
                frame = from_picamera(frame, self.cfg.pixel_format, self.cfg.flip)
                self.pub.set_raw_frame(frame, quality=int(self.cfg.jpeg_quality))
                self._last_error = ""
            except Exception as exc:
                self._last_error = str(exc)
                logger.warning("Picamera2 capture failed: %s", exc)
                time.sleep(0.1)
            finally:
                if request is not None:
                    try:
                        request.release()
                    except Exception:
                        pass

    def _cv2_capture_loop(self) -> None:
        assert self._cv2_cap is not None
        pace = Pace(self._effective_fps())
        while not self._stop.is_set():
            try:
                ret, frame = self._cv2_cap.read()
                if ret and frame is not None:
                    if not pace.passes():
                        continue
                    self.pub.set_raw_frame(apply_frame_flip(frame, self.cfg.flip), quality=int(self.cfg.jpeg_quality))
                    self._last_error = ""
                else:
                    time.sleep(0.05)
            except Exception as exc:
                self._last_error = str(exc)
                logger.warning("OpenCV capture failed: %s", exc)
                time.sleep(0.1)
