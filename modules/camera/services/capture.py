from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple, Union

try:
    import cv2  # type: ignore
except Exception as exc:
    cv2 = None  # type: ignore
    CV2_IMPORT_ERROR: Optional[str] = repr(exc)
else:
    CV2_IMPORT_ERROR = None

PICAM_AVAILABLE = False
PICAM_IMPORT_ERROR: Optional[str] = None
Picamera2 = None  # type: ignore

try:
    from picamera2 import Picamera2 as _PicamClass  # type: ignore

    Picamera2 = _PicamClass
    PICAM_AVAILABLE = True
except Exception as exc:
    PICAM_IMPORT_ERROR = repr(exc)
    _path_before = list(sys.path)
    for path in ("/usr/lib/python3/dist-packages", "/usr/local/lib/python3/dist-packages"):
        if os.path.isdir(path) and path not in sys.path:
            sys.path.append(path)
    try:
        from picamera2 import Picamera2 as _PicamClass  # type: ignore

        Picamera2 = _PicamClass
        PICAM_AVAILABLE = True
        PICAM_IMPORT_ERROR = None
    except Exception as second_exc:
        sys.path[:] = _path_before  # another Python's packages must not fill in for ours
        Picamera2 = None
        PICAM_IMPORT_ERROR = repr(second_exc)

from modules.common.runtime_target import assert_raspberry_pi, detect_runtime_target, is_wsl
from modules.common.system_python import system_python_with
from .capture_bridge import CameraBridge, CameraProcess
from .capture_loops import CaptureLoopsMixin
from .frame_tools import Pace, apply_frame_flip, from_jpeg, to_jpeg
from .windows_webcam import NO_FFMPEG, WindowsWebcam, windows_ffmpeg

logger = logging.getLogger("camera.capture")
MetadataListener = Callable[[Dict[str, Any]], None]


@dataclass
class CaptureConfig:
    size: Tuple[int, int] = (1280, 720)
    pixel_format: str = "RGB888"
    target_fps: int = 30
    backend: str = "auto"  # the camera of a Pi when there is one, else the webcam; "opencv": only the webcam
    source: Union[int, str] = 0
    jpeg_quality: int = 80
    flip: str = "none"
    camera_num: int = 0
    frozen_after_s: float = 3.0  # a picture older than this is not what the camera sees now
    imx500: Optional[Dict[str, Any]] = None  # Imx500Config for the bridge: read there what the camera recognised
    bridge: Dict[str, Any] = field(default_factory=dict)  # restart_waits_s, silence_s, first_picture_s
    webcam: Dict[str, Any] = field(default_factory=dict)  # name, ffmpeg, first_picture_s: only in WSL


CAMERA_CAPTURE_LAZY_OPEN_CONTRACT = True
CAMERA_CAPTURE_IMPORT_STARTS_DEVICE = False
CAMERA_START_STOP_REQUIRES_EXPLICIT_ROUTE_CALL = True
CAMERA_CAPTURE_STATUS_TRUTH_CONTRACT = True
CAMERA_CAPTURE_STATUS_ROLE = "capture_state_truth_provider"
CAMERA_CAPTURE_STATUS_DOES_NOT_OPEN_DEVICE = True


class FramePublisher:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._frame_bytes: Optional[bytes] = None
        self._raw_frame: Optional[Any] = None
        self._jpeg_quality: int = 80
        self._frame_ts = 0.0
        self._frame_count = 0
        self._subscribers = 0

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return self._subscribers

    def acquire_subscriber(self) -> int:
        with self._lock:
            self._subscribers += 1
            return self._subscribers

    def release_subscriber(self) -> int:
        with self._lock:
            if self._subscribers > 0:
                self._subscribers -= 1
            return self._subscribers

    @contextmanager
    def subscriber_session(self) -> Iterator[None]:
        self.acquire_subscriber()
        try:
            yield
        finally:
            self.release_subscriber()

    def wake_all(self) -> None:
        with self._lock:
            self._cond.notify_all()

    def set_raw_frame(self, raw_frame: Any, quality: int = 80) -> None:
        """Store raw numpy array and lazily encode JPEG only when requested."""
        with self._lock:
            self._raw_frame = raw_frame
            self._frame_bytes = None
            self._jpeg_quality = quality
            self._frame_ts = time.time()
            self._frame_count += 1
            self._cond.notify_all()

    def set_jpeg(self, jpeg_bytes: bytes) -> None:
        with self._lock:
            self._frame_bytes = jpeg_bytes
            self._raw_frame = None
            self._frame_ts = time.time()
            self._frame_count += 1
            self._cond.notify_all()

    def get_jpeg(self) -> Optional[bytes]:
        with self._lock:
            if self._frame_bytes is not None:
                return self._frame_bytes
            if self._raw_frame is not None and cv2 is not None:
                self._frame_bytes = to_jpeg(self._raw_frame, self._jpeg_quality) or None
            return self._frame_bytes

    @property
    def age_s(self) -> Optional[float]:
        with self._lock:
            return max(0.0, time.time() - self._frame_ts) if self._frame_ts else None

    def wait_for_frame(
        self,
        after_count: int = 0,
        timeout: float = 0.5,
        stop_event: Optional[threading.Event] = None,
    ) -> Tuple[int, Optional[bytes]]:
        deadline = time.monotonic() + max(0.01, float(timeout))
        with self._cond:
            while self._frame_count <= after_count:
                if stop_event is not None and stop_event.is_set():
                    return self._frame_count, None
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return self._frame_count, None
                self._cond.wait(timeout=remaining)
            if stop_event is not None and stop_event.is_set():
                return self._frame_count, None
            return self._frame_count, self.get_jpeg()

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "has_frame": (self._frame_bytes is not None) or (self._raw_frame is not None),
                "frame_count": self._frame_count,
                "subscribers": self._subscribers,
                "last_frame_age_s": self.age_s,
            }


class CameraCapture(CaptureLoopsMixin):
    def __init__(self, cfg: CaptureConfig, publisher: FramePublisher) -> None:
        self.cfg = cfg
        self.pub = publisher
        self._state_lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._picam: Optional[Any] = None
        self._bridge: Optional[CameraProcess] = None
        self._cv2_cap: Optional[Any] = None
        self._listeners_lock = threading.RLock()
        self._metadata_listeners: List[MetadataListener] = []
        self._last_error = ""

    @property
    def picam(self) -> Optional[Any]:
        return self._picam

    @property
    def running(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    @property
    def bridged(self) -> bool:
        """The camera of the Pi runs in the system's own Python, which also reads the AI camera."""
        return isinstance(self._bridge, CameraBridge)

    @property
    def stands_still(self) -> bool:
        """It is the webcam of a computer: it does not turn with the robot's head."""
        here = self.running and self._picam is None and not self.bridged
        return here and not detect_runtime_target().is_raspberry_pi

    @property
    def last_error(self) -> str:
        return self._last_error or (self._bridge.error if self._bridge is not None else "")

    @property
    def gave_up(self) -> bool:
        return bool(self.last_error and not self.running)

    @property
    def sees(self) -> bool:
        """There is a picture, and it is from now."""
        age = self.pub.age_s
        return bool(self.running and age is not None and age <= self.cfg.frozen_after_s)

    def subscribe_metadata(self, listener: MetadataListener) -> Callable[[], None]:
        with self._listeners_lock:
            self._metadata_listeners.append(listener)

        def unsubscribe() -> None:
            with self._listeners_lock:
                if listener in self._metadata_listeners:
                    self._metadata_listeners.remove(listener)

        return unsubscribe

    def _effective_fps(self) -> int:
        return max(1, int(self.cfg.target_fps))

    def _run(self, name: str, loop: Callable[..., None], *args: Any) -> None:
        self._stop.clear()
        self._last_error = ""
        self._thread = threading.Thread(target=loop, args=args, name=name, daemon=True)
        self._thread.start()

    def start(self) -> bool:
        with self._state_lock:
            if self.running:
                return True
            assert_raspberry_pi()

            fps = self._effective_fps()
            backend_pref = str(self.cfg.backend or "auto").strip().lower()
            if backend_pref not in {"opencv", "opencv_v4l2", "v4l2", "cv2"}:
                if self._start_picamera(fps) or self._start_bridge(fps):
                    return True
            if self._start_opencv(fps) or self._start_windows_webcam(fps):
                return True

            reason = NO_FFMPEG if is_wsl() else str(PICAM_IMPORT_ERROR or "No suitable camera backend")
            if os.environ.get("SENTRYBOT_ALLOW_PC_FALLBACK") == "1" or os.environ.get("SENTRYBOT_PROFILE") in {"pc", "pc-test"}:
                self._last_error = reason
                logger.warning("Camera hardware unavailable (PC/WSL fallback mode): %s", reason)
                return False
            raise RuntimeError(f"Picamera2 unavailable: {reason}")

    def _start_picamera(self, fps: int) -> bool:
        if Picamera2 is None:
            return False
        if cv2 is None:
            raise RuntimeError(f"OpenCV JPEG encoder unavailable: {CV2_IMPORT_ERROR}")
        try:
            camera = Picamera2(int(self.cfg.camera_num))
            configuration = camera.create_video_configuration(
                main={"size": tuple(self.cfg.size), "format": str(self.cfg.pixel_format)},
                controls={"FrameRate": float(fps)},
                buffer_count=6,
                queue=True,
            )
            camera.configure(configuration)
            camera.start()
        except Exception as exc:
            logger.warning("In-process Picamera2 start failed: %s; trying bridge...", exc)
            return False
        self._picam = camera
        self._run("picamera2-capture", self._capture_loop)
        return True

    def _start_bridge(self, fps: int) -> bool:
        python = system_python_with("picamera2")
        if python is None:
            return False
        settings = {
            "camera_num": int(self.cfg.camera_num),
            "size": list(self.cfg.size),
            "pixel_format": str(self.cfg.pixel_format),
            "fps": fps,
            "jpeg_quality": int(self.cfg.jpeg_quality),
            "flip": str(self.cfg.flip),
            "imx500": self.cfg.imx500,
        }
        self._bridge = CameraBridge(python, settings, self.pub.set_jpeg, self._notify_metadata, **self.cfg.bridge)
        self._run("picamera2-bridge", self._bridge.run, self._stop)
        logger.info("Camera runs in the system's own Python (%s)", python)
        return True

    def _start_opencv(self, fps: int) -> bool:
        if cv2 is None:
            return False
        target = int(self.cfg.camera_num) if self.cfg.source in (None, "") else self.cfg.source
        try:
            cap = cv2.VideoCapture(target)
            if not cap.isOpened():
                cap.release()
                return False
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.cfg.size[0])
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.size[1])
            cap.set(cv2.CAP_PROP_FPS, fps)
        except Exception as exc:
            logger.warning("OpenCV VideoCapture start failed: %s", exc)
            return False
        self._cv2_cap = cap
        self._run("cv2-capture", self._cv2_capture_loop)
        logger.info("OpenCV VideoCapture started for source %s", target)
        return True

    def _start_windows_webcam(self, fps: int) -> bool:
        ffmpeg = windows_ffmpeg(str(self.cfg.webcam.get("ffmpeg") or "")) if is_wsl() else None
        if ffmpeg is None:
            return False
        pace = Pace(fps)
        patience = {**self.cfg.bridge, "first_picture_s": float(self.cfg.webcam.get("first_picture_s", 20.0))}
        self._bridge = WindowsWebcam(
            ffmpeg, str(self.cfg.webcam.get("name") or ""), self.cfg.size,
            lambda picture: self._publish_jpeg(picture) if pace.passes() else None, **patience,
        )
        self._run("windows-webcam", self._bridge.run, self._stop)
        logger.info("The webcam of Windows is read through %s", ffmpeg)
        return True

    def _publish_jpeg(self, picture: bytes) -> None:
        if str(self.cfg.flip or "none").lower() == "none":
            self.pub.set_jpeg(picture)
        else:
            self.pub.set_raw_frame(apply_frame_flip(from_jpeg(picture), self.cfg.flip), quality=int(self.cfg.jpeg_quality))

    def stop(self) -> None:
        with self._state_lock:
            self._stop.set()
            self.pub.wake_all()

            if self._bridge is not None:
                self._bridge.close()  # first, or the loop would wait for the next picture

            thread = self._thread
            self._thread = None
            if thread and thread.is_alive():
                thread.join(timeout=5.0)
            self._bridge = None

            camera = self._picam
            self._picam = None
            if camera is not None:
                try:
                    camera.stop()
                except Exception:
                    pass
                try:
                    camera.close()
                except Exception:
                    pass

            cap = self._cv2_cap
            self._cv2_cap = None
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass

    def status(self) -> Dict[str, Any]:
        backend = str(getattr(self.cfg, "backend", "auto") or "auto")
        if self._bridge is not None:
            backend = "picamera2_bridge" if self.bridged else "windows_webcam"
        elif self._cv2_cap is not None:
            backend = "opencv_v4l2"
        elif self._picam is not None:
            backend = "picamera2"

        return {
            "backend": backend,
            "camera_num": int(self.cfg.camera_num),
            "source": getattr(self.cfg, "source", self.cfg.camera_num),
            "size": {"width": int(self.cfg.size[0]), "height": int(self.cfg.size[1])},
            "pixel_format": str(self.cfg.pixel_format),
            "frame_rate": self._effective_fps(),
            "jpeg_quality": int(self.cfg.jpeg_quality),
            "running": self.running,
            "gave_up": self.gave_up,
            "sees": self.sees,
            "bridge_restarts": self._bridge.restarts if self._bridge is not None else 0,
            "picamera2_available": bool(PICAM_AVAILABLE or self.bridged),
            "picamera2_import_error": PICAM_IMPORT_ERROR,
            "opencv_available": cv2 is not None,
            "opencv_import_error": CV2_IMPORT_ERROR,
            "last_error": self.last_error,
            **self.pub.status(),
        }

    async def mjpeg_generator(self, fps: int):
        boundary = b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
        interval = 1.0 / max(1, int(fps))
        last_count = 0
        last_emit = 0.0
        with self.pub.subscriber_session():
            while not self._stop.is_set() and self.running:
                new_count, frame = await asyncio.to_thread(
                    self.pub.wait_for_frame,
                    last_count,
                    min(0.5, interval),
                    self._stop,
                )
                if self._stop.is_set() or not self.running:
                    break
                if frame and new_count > last_count:
                    last_count = new_count
                    yield boundary + frame + b"\r\n"
                    now = time.monotonic()
                    sleep_for = interval - (now - last_emit) if last_emit else 0.0
                    last_emit = now
                    if sleep_for > 0.002:
                        await asyncio.sleep(sleep_for)

    async def snapshot(self) -> Optional[bytes]:
        """What the camera sees now; nothing when it stands still, an old picture would be a lie."""
        return await asyncio.to_thread(self.pub.get_jpeg) if self.sees else None


__all__ = [
    "CameraCapture",
    "CaptureConfig",
    "FramePublisher",
    "PICAM_AVAILABLE",
    "PICAM_IMPORT_ERROR",
]
