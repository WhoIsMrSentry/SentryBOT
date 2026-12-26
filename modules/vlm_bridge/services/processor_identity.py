"""Who and what is in the camera picture, and how somebody's face is learned."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

try:
    import cv2
except ImportError:
    cv2 = None  # type: ignore

from .people_list import UNKNOWN, Box
from .people_watch import PeopleWatch
from .processor_follow import _clamp
from .processor_identity_events import ProcessorIdentityEventsMixin
from .scene_text import is_person
from .vision_event_bus import EVENT_FACE_EMOTION

logger = logging.getLogger("vlm_bridge.identity")

_CHIP_MAX_AGE_S = 1.5


class ProcessorIdentityMixin(ProcessorIdentityEventsMixin):
    """The people list, the things the camera chip finds, and learning faces."""

    people_watch: PeopleWatch
    face_manager: Any
    event_bus: Optional[Any]
    mode_flags: Dict[str, bool]
    mode_categories: Dict[str, Dict[str, bool]]
    latest_results: List[Dict[str, Any]]
    head_arbiter: Optional[Any]
    _follow_cfg: Dict[str, Any]
    _onsensor_bus: Optional[Any]
    _onsensor_unsub: Optional[Callable[[], None]]
    _onsensor_lock: threading.Lock
    _latest_onsensor: Optional[Any]
    person_identity: Optional[Any]
    _camera_pose: Optional[Tuple[float, float]] = None

    # -- one picture ---------------------------------------------------------------------
    def _analyze_frame(self, frame: Any, enable_follow: bool) -> List[Dict[str, Any]]:
        """Who and what is there; without ``enable_follow`` a single picture that nobody has to remember."""
        self._last_frame_size = (frame.shape[1], frame.shape[0])
        if not enable_follow:
            return self._as_allowed(self.people_watch.glance(frame))
        chip = self._onsensor_active()
        people: List[Dict[str, Any]] = []
        if self.mode_flags.get("people", True):
            bodies = self._onsensor_boxes_for_label(frame.shape, "person") if chip else []
            people = self.people_watch.look(frame, bodies, self._camera_turned(frame.shape))
            self._tell_gaze(people, frame.shape)
        if self._follow_active:
            self._follow_in(frame, people)
        things = self._onsensor_object_results(frame.shape) if chip else []
        return self._as_allowed(self.people_watch.results() if people or self.mode_flags.get("people", True) else []) + things

    def _as_allowed(self, people: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        faces, width_height = self.mode_flags.get("faces", True), self._last_frame_size
        return [
            {**person, "name": person["name"] if faces else UNKNOWN, "side": self._side_of(person["bbox"], width_height)}
            for person in people
        ]

    def _side_of(self, box: Any, width_height: Tuple[int, int]) -> str:
        return self.side_of(self.aim_at((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, *width_height)[0])

    def _follow_in(self, frame: Any, people: List[Dict[str, Any]]) -> None:
        """Keep the head on whom it follows; the tracker helps out where the people list has lost them."""
        tracked, person = self._update_tracker(frame), self._whom_to_follow(people)
        if person is not None:
            self._lock_tracker(frame, person["bbox"])
        elif tracked is not None:
            person = {"bbox": list(tracked)}
        if person is not None:
            self._drive_follow(person, frame.shape)
        else:
            self._sweep_on_target_lost()

    def _camera_turned(self, frame_shape: Tuple[int, ...]) -> Tuple[float, float]:
        """How many pixels everything moved in the picture because the head turned since the last one."""
        cfg, arbiter = self._follow_cfg, self.head_arbiter
        if arbiter is None or not cfg.get("camera_on_head", True):
            return 0.0, 0.0
        pose = arbiter.position_at(time.time() - float(cfg.get("frame_latency_s", 0.15)))
        before, self._camera_pose = self._camera_pose or pose, pose
        return (
            (before[0] - pose[0]) * self._axis_sign("invert_pan") * frame_shape[1] / float(cfg.get("hfov_deg", 66.0)),
            (before[1] - pose[1]) * self._axis_sign("invert_tilt") * frame_shape[0] / float(cfg.get("vfov_deg", 52.0)),
        )

    def _tell_gaze(self, people: List[Dict[str, Any]], frame_shape: Tuple[int, ...]) -> None:
        gaze = getattr(self, "soft_gaze", None)
        if gaze is not None:
            gaze.seen(people, frame_shape)

    @staticmethod
    def _draw(frame: Any, results: List[Dict[str, Any]]) -> Any:
        """The picture for the consoles, with everybody in a box."""
        drawn = frame.copy()
        for person in filter(is_person, results):
            x1, y1, x2, y2 = person["bbox"]
            color = (255, 100, 40) if person["name"] != UNKNOWN else (0, 220, 0)
            distance = f" {person['distance_m']:.1f}m" if person.get("distance_m") else ""
            label = f"{person['name'] if person['name'] != UNKNOWN else 'person'} {person['confidence']:.2f}{distance}"
            cv2.rectangle(drawn, (x1, y1), (x2, y2), color, 2)
            cv2.putText(drawn, label, (x1, max(14, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
        return drawn

    def _publish_face_emotion_event(self, person_key: str, name: str, emotion: str, confidence: float) -> None:
        if self.event_bus is None or emotion.lower() in {"", "neutral"} or confidence < self._face_emotion_event_min_confidence:
            return
        now = time.time()
        previous, at = self._last_face_emotion_event.get(person_key, ("", 0.0))
        if previous == emotion and now - at < self._face_emotion_event_cooldown_s:
            return
        self._last_face_emotion_event[person_key] = (emotion, now)
        self.event_bus.publish(EVENT_FACE_EMOTION, {
            "name": name, "emotion": emotion, "confidence": round(confidence, 3), "source": "face_emotion",
        })

    def people_in(self, frame: Any) -> List[Dict[str, Any]]:
        """Who is there now; the picture is searched when nobody has done it yet."""
        results = list(self.latest_results) or self._analyze_frame(frame, enable_follow=False)
        return [r for r in results if is_person(r)]

    # -- learning a face -----------------------------------------------------------------
    def learn_face(self, name: str) -> Dict[str, Any]:
        """Learn the face in front of the camera from several pictures of the next moments."""
        if self.face_manager is None:
            return {"ok": False, "reason": "no_recognition"}
        name = str(name or "").strip()
        learned = self.face_manager.learn(name, self._next_pictures(), self._is_owner)
        if learned["ok"]:
            self.people_watch.look_again()
        return learned

    def _next_pictures(self) -> Iterator[Any]:
        cfg = self.people_watch.cfg
        for number in range(int(cfg["enroll_pictures"])):
            if number:
                time.sleep(float(cfg["enroll_every_s"]))
            frame = self._grab_frame()
            if frame is not None:
                yield frame

    # -- the camera chip -----------------------------------------------------------------
    def attach_onsensor_bus(self, bus: Any) -> None:
        if bus is None:
            return
        if self._onsensor_unsub is not None:
            try:
                self._onsensor_unsub()
            except Exception:
                pass
            self._onsensor_unsub = None
        self._onsensor_bus = bus
        if hasattr(bus, "subscribe"):
            try:
                self._onsensor_unsub = bus.subscribe(self._on_sensor_snapshot)
            except Exception as exc:
                logger.debug("onsensor subscribe failed: %s", exc)

    def _on_sensor_snapshot(self, snapshot: Any) -> None:
        with self._onsensor_lock:
            self._latest_onsensor = snapshot

    def _latest_onsensor_snapshot(self) -> Optional[Any]:
        """What the camera chip found last; None when that is no longer the present."""
        with self._onsensor_lock:
            snapshot = self._latest_onsensor
        fresh = snapshot is not None and time.time() - float(getattr(snapshot, "ts", 0.0) or 0.0) <= _CHIP_MAX_AGE_S
        return snapshot if fresh else None

    def _onsensor_active(self) -> bool:
        if self._onsensor_bus is None:
            return False
        flags = self.mode_categories.get("onsensor", {})
        return bool(flags.get("tiny_detect", False))

    def _onsensor_boxes_for_label(self, frame_shape: Tuple[int, ...], label: str) -> List[Box]:
        snap = self._latest_onsensor_snapshot()
        if snap is None:
            return []
        h, w = frame_shape[:2]
        boxes: List[Box] = []
        for det in getattr(snap, "detections", []) or []:
            if str(getattr(det, "label", "")).strip().lower() != label.strip().lower():
                continue
            bbox = getattr(det, "bbox_xyxy_norm", None)
            if not bbox or len(bbox) != 4:
                continue
            x1n, y1n, x2n, y2n = [float(v) for v in bbox]
            if max(x2n, y2n) <= 1.5:
                x1 = int(_clamp(int(x1n * w), 0, w - 1))
                y1 = int(_clamp(int(y1n * h), 0, h - 1))
                x2 = int(_clamp(int(x2n * w), 0, w))
                y2 = int(_clamp(int(y2n * h), 0, h))
            else:
                x1 = int(_clamp(int(x1n), 0, w - 1))
                y1 = int(_clamp(int(y1n), 0, h - 1))
                x2 = int(_clamp(int(x2n), 0, w))
                y2 = int(_clamp(int(y2n), 0, h))
            if x2 > x1 and y2 > y1:
                boxes.append((x1, y1, x2, y2))
        return boxes

    def _onsensor_object_results(self, frame_shape: Optional[Tuple[int, ...]] = None) -> List[Dict[str, Any]]:
        snap = self._latest_onsensor_snapshot()
        if snap is None:
            return []
        w = int(frame_shape[1]) if frame_shape is not None and len(frame_shape) >= 2 else int(getattr(snap, "width", 0) or 0)
        h = int(frame_shape[0]) if frame_shape is not None and len(frame_shape) >= 2 else int(getattr(snap, "height", 0) or 0)
        results: List[Dict[str, Any]] = []
        for det in getattr(snap, "detections", []) or []:
            label = str(getattr(det, "label", "")).strip()
            if not label or label.lower() == "person":
                continue
            raw_norm = [float(v) for v in (getattr(det, "bbox_xyxy_norm", []) or [])]
            bbox: List[Any] = raw_norm
            coord_space = "norm"
            if len(raw_norm) == 4 and w > 0 and h > 0 and max(raw_norm) <= 1.5:
                x1 = _clamp(int(raw_norm[0] * w), 0, w - 1)
                y1 = _clamp(int(raw_norm[1] * h), 0, h - 1)
                x2 = _clamp(int(raw_norm[2] * w), x1 + 1, w)
                y2 = _clamp(int(raw_norm[3] * h), y1 + 1, h)
                bbox = [x1, y1, x2, y2]
                coord_space = "px"
            results.append(
                {
                    "label": label,
                    "confidence": float(getattr(det, "score", 0.0) or 0.0),
                    "bbox": bbox,
                    "bbox_xyxy_norm": raw_norm,
                    "coord_space": coord_space,
                    "distance_m": None,
                    "name": "",
                    "source": "imx500",
                }
            )
        return results
