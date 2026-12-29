from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import cv2
except ImportError:
    cv2 = None  # type: ignore
import requests

from modules.common.failure_log import note_failure

from .people_list import UNKNOWN, overlap
from .person_identity import OWNER_LEVEL

_FOLLOW_LOCK_INIT_LOCK = threading.Lock()
_AHEAD_DEG = 15.0  # closer to the middle than this is straight ahead
_SAME_PLACE = 0.2  # the tracker and the people list agree on somebody when their boxes share this much

try:
    from .head_control_arbiter import HeadCommand
except Exception:
    HeadCommand = None  # type: ignore

try:
    from .vision_event_bus import (
        EVENT_FOLLOW_START,
        EVENT_FOLLOW_STOP,
    )
except Exception:
    EVENT_FOLLOW_START = "follow_start"
    EVENT_FOLLOW_STOP = "follow_stop"

logger = logging.getLogger("vlm_bridge.follow")


def _create_csrt_tracker() -> Optional[Any]:
    from . import processor

    return processor._create_csrt_tracker()


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


class ProcessorFollowMixin:
    """Follow and CSRT tracking logic for VisionProcessor."""

    _follow_cfg: Dict[str, Any]
    _follow_active: bool
    _follow_target: Optional[str]  # a name; without one whoever was nearest when it began
    _follow_owner: bool = False
    _follow_track_id: Optional[int] = None  # who this is in the list of people
    _follow_tracker: Optional[Any]
    _follow_lost_frames: int
    _follow_last_track_ts: float
    _follow_current_bbox: Optional[Tuple[int, int, int, int]]
    _track_callback: Optional[Callable[..., Any]]
    processing_mode: str
    _camera_hardware_available: bool
    event_bus: Optional[Any]
    head_arbiter: Optional[Any]
    _gateway_base: str
    person_identity: Optional[Any] = None
    face_manager: Optional[Any] = None
    latest_results: List[Dict[str, Any]]

    def _follow_lock_obj(self):
        # Race-free lazy init (R8): two threads must never create separate
        # locks, or mutual exclusion silently disappears.
        lock = getattr(self, "_follow_lock", None)
        if lock is None:
            with _FOLLOW_LOCK_INIT_LOCK:
                lock = getattr(self, "_follow_lock", None)
                if lock is None:
                    lock = threading.RLock()
                    self._follow_lock = lock
        return lock

    def set_track_callback(self, callback: Callable[..., Any]) -> None:
        self._track_callback = callback

    def start_follow(self, person: Optional[str] = None) -> Dict[str, Any]:
        """Keep the head on somebody: a name, "owner", or nobody in particular for whoever is nearest.

        A name whose face was never shown is refused. The owner is then the nearest person, and ``note`` says so.
        """
        if not self._follow_cfg.get("enabled", True):
            return {"ok": False, "error": "follow mode disabled"}
        name = str(person or "").strip()
        owner = name.lower() == "owner" or self._is_owner(name)
        known = self._face_of(name, owner)
        if name and not known and not owner:
            return {"ok": False, "error": "face_unknown", "person": name}

        with self._follow_lock_obj():
            self._follow_active = True
            self._follow_target = known or None
            self._follow_owner = bool(owner and known)
            self._follow_track_id = None
            self._follow_tracker = None
            self._follow_lost_frames = 0
            self._follow_current_bbox = None
            target = self._follow_target

        if self.processing_mode == "local":
            if not self._camera_hardware_available:
                with self._follow_lock_obj():
                    self._follow_active = False
                    self._follow_target = None
                    self._follow_tracker = None
                    self._follow_lost_frames = 0
                    self._follow_current_bbox = None
                return {"ok": False, "error": "camera_disabled"}
            if hasattr(self, "start_stream_processing"):
                self.start_stream_processing()

        if self.event_bus is not None:
            self.event_bus.publish(EVENT_FOLLOW_START, {"target": target})

        status = {**self.follow_status(), "ok": True}
        if owner and not known:
            status["note"] = "owner_face_unknown"
        return status

    def _is_owner(self, name: str) -> bool:
        return bool(name) and self.person_identity is not None and bool(self.person_identity.is_owner(name))

    def _face_of(self, name: str, owner: bool) -> str:
        """The name under which this face was learned; empty when nobody has shown it."""
        faces = list(getattr(self.face_manager, "known_face_names", None) or [])
        return next((face for face in faces if face.lower() == name.lower() or (owner and self._is_owner(face))), "")

    def _whom_to_follow(self, people: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """The person who was asked for; without a name the one it has been so far, or the nearest."""
        followed = next((p for p in people if p.get("track_id") and p.get("track_id") == self._follow_track_id), None)
        if self._follow_target:
            person = next((p for p in people if self._is_asked_for(p)), None)
            if person is None and followed is not None and str(followed.get("name") or UNKNOWN) == UNKNOWN:
                person = followed  # looks aside for a moment
        else:
            person = followed or next(iter(people), None)
        if person is not None:
            self._follow_track_id = person.get("track_id")
        return person

    def _is_asked_for(self, person: Dict[str, Any]) -> bool:
        if self._follow_owner and int(person.get("recognition_level") or 0) >= OWNER_LEVEL:
            return True
        return str(person.get("name") or "").strip().lower() == str(self._follow_target or "").lower()

    def stop_follow(self) -> Dict[str, Any]:
        with self._follow_lock_obj():
            self._follow_active = False
            self._follow_target = self._follow_track_id = None
            self._follow_owner = False
            self._follow_tracker = None
            self._follow_lost_frames = 0
            self._follow_current_bbox = None
            self._sweep_step = 0
        if self.head_arbiter is not None and hasattr(self.head_arbiter, "unlock"):
            try:
                self.head_arbiter.unlock()
            except Exception:
                pass
        if self.event_bus is not None:
            self.event_bus.publish(EVENT_FOLLOW_STOP, {})
        return {"ok": True, **self.follow_status()}

    def follow_status(self) -> Dict[str, Any]:
        with self._follow_lock_obj():
            return {
                "active": bool(self._follow_active),
                "target": self._follow_target,
                "owner": self._follow_owner,
                "in_view": any(self._is_asked_for(p) for p in self.latest_results) if self._follow_target else None,
                "tracking": bool(self._follow_tracker is not None),
                "bbox": list(self._follow_current_bbox) if self._follow_current_bbox else None,
                "mode": self.processing_mode,
            }

    def _update_tracker(self, frame: Any) -> Optional[Tuple[int, int, int, int]]:
        with self._follow_lock_obj():
            if not self._follow_active:
                return None
            if getattr(self, "_onsensor_active", lambda: False)():
                if self._follow_target:
                    return None  # the chip knows no names
                snap = getattr(self, "_latest_onsensor_snapshot", lambda: None)()
                if snap is not None and getattr(snap, "target_track_id", None) is not None:
                    for det in getattr(snap, "detections", []):
                        if getattr(det, "track_id", None) == snap.target_track_id:
                            bbox = getattr(det, "bbox_xyxy_norm", None)
                            if bbox and len(bbox) == 4:
                                h, w = frame.shape[:2]
                                x1n, y1n, x2n, y2n = [float(v) for v in bbox]
                                if max(x2n, y2n) <= 1.5:
                                    x1, y1 = int(_clamp(int(x1n * w), 0, w - 1)), int(_clamp(int(y1n * h), 0, h - 1))
                                    x2, y2 = int(_clamp(int(x2n * w), 0, w)), int(_clamp(int(y2n * h), 0, h))
                                else:
                                    x1, y1 = int(_clamp(int(x1n), 0, w - 1)), int(_clamp(int(y1n), 0, h - 1))
                                    x2, y2 = int(_clamp(int(x2n), 0, w)), int(_clamp(int(y2n), 0, h))
                                if x2 > x1 and y2 > y1:
                                    self._follow_current_bbox = (x1, y1, x2, y2)
                                    self._follow_lost_frames = 0
                                    return self._follow_current_bbox
                self._follow_lost_frames += 1
                if self._follow_lost_frames >= int(self._follow_cfg.get("max_lost_frames", 18)):
                    self._follow_current_bbox = None
                return None

            if self._follow_tracker is None:
                return None
            try:
                ok, box = self._follow_tracker.update(frame)
            except Exception:
                ok, box = False, None

            if not ok or box is None:
                self._follow_lost_frames += 1
                if self._follow_lost_frames >= int(self._follow_cfg.get("max_lost_frames", 18)):
                    self._follow_tracker = None
                    self._follow_current_bbox = None
                return None

            self._follow_lost_frames = 0
            x, y, w, h = [int(v) for v in box]
            x1, y1, x2, y2 = x, y, x + w, y + h
            self._follow_current_bbox = (x1, y1, x2, y2)
            return self._follow_current_bbox

    def _lock_tracker(self, frame: Any, box: List[int]) -> None:
        """Let the tracker carry on with this person when the next pictures do not show them well."""
        with self._follow_lock_obj():
            if not self._follow_active:
                return
            if getattr(self, "_onsensor_active", lambda: False)():
                self._follow_tracker = None
                return
            x1, y1, x2, y2 = (int(v) for v in box)
            current = self._follow_current_bbox
            if self._follow_tracker is not None and current and overlap(current, (x1, y1, x2, y2)) >= _SAME_PLACE:
                return
            tracker = _create_csrt_tracker()
            if tracker is None:
                return
            try:
                if tracker.init(frame, (x1, y1, x2 - x1, y2 - y1)) is False:  # None: OpenCV 4.5 and newer
                    return
            except Exception:
                return
            self._follow_tracker = tracker
            self._follow_lost_frames = 0
            self._follow_current_bbox = (x1, y1, x2, y2)

    def _drive_follow(self, person: Dict[str, Any], frame_shape: Tuple[int, ...]) -> None:
        """Turn the head toward this person."""
        with self._follow_lock_obj():
            now = time.monotonic()
            if not self._follow_active or now - self._follow_last_track_ts < float(self._follow_cfg.get("track_interval_s", 0.12)):
                return
            x1, y1, x2, y2 = (int(v) for v in person["bbox"])
            h, w = frame_shape[:2]
            cx, cy = (x1 + x2) * 0.5, (y1 + y2) * 0.5
            dx_norm = (cx - (w * 0.5)) / max(1.0, w * 0.5)
            if abs(dx_norm) > 0.05:
                self._last_target_dir_x = (1 if dx_norm > 0 else -1) * self._axis_sign("invert_pan")
            self._sweep_step = 0
            self._follow_lost_frames = 0
            pan, tilt = self.aim_at(cx, cy, w, h, gain=float(self._follow_cfg.get("gain", 0.6)))
            self._last_known_pan, self._last_known_tilt = float(pan), float(tilt)
            self._follow_last_track_ts = now
            source, priority = self._follow_rank(85, 75)
            lock_ttl = float(self._follow_cfg.get("active_lock_ttl_s", 2.0))
            if lock_ttl > 0.0 and hasattr(self.head_arbiter, "lock_source"):
                self.head_arbiter.lock_source(source, duration_s=lock_ttl)
        self._move_head(pan, tilt, source, priority)

    def _follow_rank(self, owner: int, others: int) -> Tuple[str, int]:
        """Under which name and how urgently the head is moved."""
        return ("owner_follow", owner) if self._follow_owner else ("active_speaker", others)

    def _axis_sign(self, key: str) -> int:
        return -1 if self._follow_cfg.get(key, False) else 1

    def aim_at(
        self, cx: float, cy: float, frame_w: float, frame_h: float, gain: float = 1.0, at: Optional[float] = None
    ) -> Tuple[float, float]:
        """Head angles that bring an image point toward the centre of the view.

        A camera on the head sees the error relative to where the head was when the frame was
        taken (``at``, now if not given); a camera on the body sees it relative to the centre.
        """
        cfg = self._follow_cfg
        pan_err = (cx / max(1.0, frame_w) - 0.5) * float(cfg.get("hfov_deg", 66.0)) * self._axis_sign("invert_pan")
        tilt_err = (cy / max(1.0, frame_h) - 0.5) * float(cfg.get("vfov_deg", 52.0)) * self._axis_sign("invert_tilt")
        base = (float(cfg.get("center_pan", 90)), float(cfg.get("center_tilt", 90)))
        if not cfg.get("camera_on_head", True):
            gain = 1.0  # an absolute angle, not a correction
        elif hasattr(self.head_arbiter, "position_at"):
            base = self.head_arbiter.position_at((at or time.time()) - float(cfg.get("frame_latency_s", 0.15)))
        return self._clamp_head(base[0] + gain * pan_err, base[1] + gain * tilt_err)

    def side_of(self, pan: float) -> str:
        """On which side of the robot something is that the head sees at this angle."""
        angle = (pan - float(self._follow_cfg.get("center_pan", 90))) * self._axis_sign("invert_pan")
        return "right" if angle > _AHEAD_DEG else "left" if angle < -_AHEAD_DEG else "ahead"

    def _clamp_head(self, pan: float, tilt: float) -> Tuple[float, float]:
        cfg = self._follow_cfg
        return (
            max(float(cfg.get("min_pan", 35)), min(float(cfg.get("max_pan", 145)), pan)),
            max(float(cfg.get("min_tilt", 65)), min(float(cfg.get("max_tilt", 125)), tilt)),
        )

    def _move_head(
        self, pan: float, tilt: float, source: str, priority: int, smooth: bool = True
    ) -> Dict[str, Any]:
        """Send one tracking move; pause the follow loop for a while when the ESP does not answer."""
        if self.head_arbiter is not None and HeadCommand is not None:
            result = self.head_arbiter.request_move(
                HeadCommand(pan=pan, tilt=tilt, source=source, priority=priority, ttl_s=1.0, smooth=smooth)
            )
        else:
            try:
                self._send_track(pan, tilt)
                result = {"ok": True, "pan": pan, "tilt": tilt}
            except Exception as exc:
                note_failure("follow move", exc, logger)
                result = {"ok": False, "reason": "move_error"}
        if result.get("reason") == "move_error":
            with self._follow_lock_obj():
                self._follow_last_track_ts = time.monotonic() + float(self._follow_cfg.get("send_fail_pause_s", 2.0))
        return result

    def _sweep_on_target_lost(self) -> Optional[Dict[str, Any]]:
        """Perform a bounded gentle sweep toward last known target direction when lost."""
        with self._follow_lock_obj():
            if not self._follow_active or not bool(self._follow_cfg.get("sweep_enabled", True)):
                return None
            self._follow_lost_frames += 1
            after_n = max(1, int(self._follow_cfg.get("sweep_after_lost_frames", 4)))
            max_steps = max(1, int(self._follow_cfg.get("sweep_max_steps", 12)))
            if self._follow_lost_frames < after_n:
                return None
            step = int(getattr(self, "_sweep_step", 0))
            if step > max_steps:
                return None
            now = time.monotonic()
            interval = max(float(self._follow_cfg.get("track_interval_s", 0.12)), 0.18)
            if now - self._follow_last_track_ts < interval:
                return None
            self._sweep_step = min(step + 1, max_steps)
            self._follow_last_track_ts = now

            direction = int(getattr(self, "_last_target_dir_x", 1) or 1)
            step_deg = float(self._follow_cfg.get("sweep_step_deg", 4.0))
            span_deg = float(self._follow_cfg.get("sweep_span_deg", 24.0))
            half_cycle = max(1, int(round(span_deg / max(1.0, step_deg))))
            phase = step % (half_cycle * 2)
            signed_offset = (phase if phase <= half_cycle else (half_cycle * 2 - phase)) * step_deg * direction
            base_pan = float(getattr(self, "_last_known_pan", self._follow_cfg.get("center_pan", 90)))
            base_tilt = float(getattr(self, "_last_known_tilt", self._follow_cfg.get("center_tilt", 90)))
            if step >= max_steps:  # nobody found: go back to the centre instead of freezing sideways
                base_pan = float(self._follow_cfg.get("center_pan", 90))
                base_tilt = float(self._follow_cfg.get("center_tilt", 90))
                signed_offset = 0.0
            pan, tilt = self._clamp_head(base_pan + signed_offset, base_tilt)
            source, priority = self._follow_rank(80, 72)

        result = self._move_head(pan, tilt, source, priority)
        if step >= max_steps and result.get("reason") == "deadband":  # centre reached
            self._sweep_step = max_steps + 1
        return result

    def _track_http_session(self) -> requests.Session:
        sess = getattr(self, "_track_session", None)
        if sess is None:
            with _FOLLOW_LOCK_INIT_LOCK:
                sess = getattr(self, "_track_session", None)
                if sess is None:
                    sess = requests.Session()
                    self._track_session = sess
        return sess

    def _send_track(self, pan: float, tilt: float) -> Any:
        """Deliver an approved head move. Raises when it did not get through.

        Carries no drive field: drive 0 would stop the wheels on every glance.
        """
        if self._track_callback is not None:
            return self._track_callback(head_pan=float(pan), head_tilt=float(tilt))
        from modules.gateway.url import gateway_url

        resp = self._track_http_session().post(
            gateway_url(self._gateway_base, "/vlm/track"),
            params={"head_pan": float(pan), "head_tilt": float(tilt)},
            timeout=0.25,
        )
        resp.raise_for_status()
        return resp.json()
