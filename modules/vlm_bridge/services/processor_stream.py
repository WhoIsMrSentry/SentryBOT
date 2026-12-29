from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any, Dict, Generator, List, Optional

try:
    import cv2
except ImportError:
    cv2 = None  # type: ignore

import requests

from modules.common.failure_log import note_failure
from modules.gateway.readiness import is_gateway_stopping

logger = logging.getLogger("vlm_bridge")


class ProcessorStreamMixin:
    """Camera capture loops, inference stream, and frame generation for VisionProcessor."""

    processing_mode: str
    hybrid_local_capture: bool
    _camera_hardware_available: bool
    camera_source: Any
    _max_camera_wait_attempts: int
    _camera_gave_up: bool
    _stop_event: threading.Event
    _capture_thread: Optional[threading.Thread]
    _inference_thread: Optional[threading.Thread]
    _frame_lock: threading.Lock
    _latest_raw_frame: Optional[Any]
    _frame_number: int
    _frame_at: float
    _camera_off_after_s: float
    people_watch: Any
    _latest_annotated_frame: Optional[bytes]
    latest_results: List[Dict[str, Any]]
    blind_mode_enabled: bool
    mode_flags: Dict[str, bool]
    action_dispatcher: Any
    semantic: Any
    _follow_active: bool

    def start_stream_processing(self) -> None:
        if not self._needs_local_capture():
            logger.debug("start_stream_processing() ignored in remote-only mode")
            return
        if not self._camera_hardware_available:
            logger.info("start_stream_processing skipped: camera hardware not available")
            return
        self._camera_gave_up = False
        if self._capture_thread and self._capture_thread.is_alive():
            return

        self._stop_event.clear()
        self._mjpeg_cond = threading.Condition()
        self._mjpeg_subscribers = 0
        self._mjpeg_seq = 0
        self._side_effect_queue: queue.Queue = queue.Queue(maxsize=2)
        self._side_effect_thread = threading.Thread(
            target=self._side_effect_loop,
            name="vlm-side-effects",
            daemon=True,
        )
        self._side_effect_thread.start()
        self._capture_thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._capture_thread.start()

        if self.processing_mode == "local":
            self._inference_thread = threading.Thread(target=self._inference_loop, daemon=True)
            self._inference_thread.start()
            logger.info("Vision processing started (OpenCV face mode)")
        else:
            self._inference_thread = threading.Thread(target=self._hybrid_vlm_loop, daemon=True)
            self._inference_thread.start()
            logger.info("Vision hybrid capture started (remote infer + local frames)")

    def _hybrid_vlm_loop(self) -> None:
        """Another computer finds the people; the model still looks at the picture of this camera."""
        while not self._stop_event.wait(1.0):
            frame = self._grab_frame()
            if frame is not None:
                self._maybe_look(frame, list(self.latest_results))

    def stop_stream_processing(self) -> None:
        if self.processing_mode != "local" and not self.hybrid_local_capture:
            return
        self._stop_event.set()
        cond = getattr(self, "_mjpeg_cond", None)
        if cond is not None:
            with cond:
                cond.notify_all()
        if self._capture_thread:
            self._capture_thread.join(timeout=2.0)
        if self._inference_thread:
            self._inference_thread.join(timeout=2.0)
        se_thread = getattr(self, "_side_effect_thread", None)
        if se_thread:
            se_thread.join(timeout=1.5)
        logger.info("Vision processing stopped")

    def _side_effect_loop(self) -> None:
        q = getattr(self, "_side_effect_queue", None)
        if q is None:
            return
        while not self._stop_event.is_set():
            try:
                results = q.get(timeout=0.25)
            except queue.Empty:
                continue
            try:
                self._dispatch_side_effects(results)
            except Exception as exc:
                logger.debug("vlm side-effect worker error: %s", exc)

    def _enqueue_side_effects(self, results: List[Dict[str, Any]]) -> None:
        q = getattr(self, "_side_effect_queue", None)
        if q is None:
            self._dispatch_side_effects(results)
            return
        snapshot = [dict(r) for r in results]
        try:
            q.put_nowait(snapshot)
        except queue.Full:
            try:
                q.get_nowait()
            except queue.Empty:
                pass
            try:
                q.put_nowait(snapshot)
            except queue.Full:
                pass

    def _dispatch_side_effects(self, parsed_results: List[Dict[str, Any]]) -> None:
        self._handle_person_interactions(parsed_results)
        if not self._follow_active:
            self._evaluate_alerts(parsed_results)
            if parsed_results and self.mode_flags.get("semantic_scene", True):
                self.action_dispatcher.emit_scene(self.semantic, parsed_results)
            if self.blind_mode_enabled and parsed_results:
                self._handle_blind_mode(parsed_results)

    def _is_http_camera_source(self) -> bool:
        src = self.camera_source
        return isinstance(src, str) and src.lower().startswith(("http://", "https://"))

    def _camera_probe_url(self) -> Optional[str]:
        if not self._is_http_camera_source():
            return None
        src = str(self.camera_source)
        if "/camera/video" in src:
            return src.replace("/camera/video", "/camera/healthz")
        return src

    def _http_camera_ready(self) -> bool:
        probe = self._camera_probe_url()
        if not probe:
            return True
        try:
            resp = requests.get(probe, timeout=1.0)
            if resp.status_code != 200:
                return False
            if probe.endswith("/healthz"):
                try:
                    data = resp.json()
                    if isinstance(data, dict) and "ok" in data:
                        return bool(data.get("ok"))
                except ValueError:
                    pass
            return True
        except Exception:
            return False

    def _capture_loop(self) -> None:
        cap: Optional[Any] = None
        open_fail_count = 0

        while not self._stop_event.is_set():
            if cap is None or not cap.isOpened():
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass

                if self._is_http_camera_source() and not self._http_camera_ready():
                    open_fail_count += 1
                    if open_fail_count % 10 == 1:
                        logger.info("Camera source not ready yet: %s, waiting...", self.camera_source)
                    time.sleep(1.0)
                    continue

                if cv2 is not None:
                    cap = cv2.VideoCapture(self.camera_source)
                if cap is None or not cap.isOpened():
                    open_fail_count += 1
                    if open_fail_count >= self._max_camera_wait_attempts:
                        if not self._camera_gave_up:
                            self._camera_gave_up = True
                            logger.warning(
                                "Could not open camera source after %d attempts: %s; pausing retries",
                                self._max_camera_wait_attempts,
                                self.camera_source,
                            )
                        time.sleep(10.0)
                        open_fail_count = 0
                        continue
                    if not self._camera_gave_up and open_fail_count == 1:
                        logger.warning(
                            "Could not open camera source: %s (attempt=%d/%d), retrying...",
                            self.camera_source,
                            open_fail_count,
                            self._max_camera_wait_attempts,
                        )
                    elif self._camera_gave_up and open_fail_count == 1:
                        logger.debug("Camera source still unavailable: %s", self.camera_source)
                    time.sleep(2.0 if self._camera_gave_up else 1.0)
                    continue

                open_fail_count = 0
                self._camera_gave_up = False
                logger.info("Camera source connected: %s", self.camera_source)

            ok, frame = cap.read()
            if not ok or frame is None:
                logger.warning("Failed to read frame, reconnecting camera source...")
                time.sleep(0.6)
                try:
                    cap.release()
                except Exception:
                    pass
                cap = None
                continue

            self._note_frame(frame)
            time.sleep(0.003)

        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

    def _note_frame(self, frame: Any) -> None:
        with self._frame_lock:
            self._latest_raw_frame = frame
            self._frame_number += 1
            self._frame_at = time.monotonic()
        self._note_picture(self._camera_off_after_s)

    def _inference_loop(self) -> None:
        """Every new picture once; without new ones the robot does not see any more."""
        done = 0
        while not self._stop_event.is_set():
            with self._frame_lock:
                number, frame = self._frame_number, self._latest_raw_frame
            if number == done or frame is None:
                if not self.sees():
                    self._nothing_to_see()
                self._stop_event.wait(0.02)
                continue
            done = number
            try:
                self._take_in(frame)
            except Exception as exc:
                note_failure("a camera picture", exc, logger)
            time.sleep(0.05)

    def _take_in(self, frame: Any) -> None:
        results = self._analyze_frame(frame, enable_follow=True)
        self.latest_results = results
        self._maybe_look(frame, results)
        self._enqueue_side_effects(results)
        if cv2 is not None and int(getattr(self, "_mjpeg_subscribers", 0) or 0) > 0:
            self._show(self._draw(frame, results))

    def _nothing_to_see(self) -> None:
        """The camera is off: that is not the same as an empty room, so nobody has left."""
        self.people_watch.camera_off()
        self.latest_results = []

    def _show(self, picture: Any) -> None:
        ok, jpeg = cv2.imencode(".jpg", picture)
        if not ok:
            return
        with self._frame_lock:
            self._latest_annotated_frame = jpeg.tobytes()
        with self._mjpeg_cond:
            self._mjpeg_seq += 1
            self._mjpeg_cond.notify_all()

    def generate_frames(self) -> Generator[bytes, None, None]:
        cond = getattr(self, "_mjpeg_cond", None)
        if cond is None:
            cond = threading.Condition()
            self._mjpeg_cond = cond
        with cond:
            self._mjpeg_subscribers = int(getattr(self, "_mjpeg_subscribers", 0)) + 1
        last_seq = -1
        try:
            while not self._stop_event.is_set() and not is_gateway_stopping():
                with cond:
                    if self._stop_event.is_set():
                        break
                    cur_seq = int(getattr(self, "_mjpeg_seq", 0))
                    if cur_seq == last_seq:
                        cond.wait(timeout=0.25)
                        cur_seq = int(getattr(self, "_mjpeg_seq", 0))
                if self._stop_event.is_set():
                    break
                frame = None
                with self._frame_lock:
                    frame = self._latest_annotated_frame
                if frame and cur_seq != last_seq:
                    last_seq = cur_seq
                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                    )
        finally:
            with cond:
                self._mjpeg_subscribers = max(0, int(getattr(self, "_mjpeg_subscribers", 1)) - 1)

    def analyze_snapshot(self) -> List[Dict[str, Any]]:
        if self.processing_mode != "local":
            return [{"error": "Local analysis disabled in remote mode"}]
        frame = self._grab_frame()
        if frame is None:
            return [{"error": "No frame available yet"}]
        return self._analyze_frame(frame, enable_follow=False)

    def _grab_frame(self) -> Optional[Any]:
        """The newest picture; None when the camera gives none, for an old one does not show the present."""
        with self._frame_lock:
            fresh = time.monotonic() - self._frame_at <= self._camera_off_after_s
            if self._latest_raw_frame is not None and fresh:
                return self._latest_raw_frame.copy()
        capturing = self._capture_thread is not None and self._capture_thread.is_alive()
        if capturing or self._is_http_camera_source() or cv2 is None:
            return None
        cap = cv2.VideoCapture(self.camera_source)
        try:
            ok, picture = cap.read() if cap.isOpened() else (False, None)
            return picture if ok else None
        finally:
            cap.release()
