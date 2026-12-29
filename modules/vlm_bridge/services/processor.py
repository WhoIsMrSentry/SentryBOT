from __future__ import annotations

VLM_PROCESSOR_LEGACY_COMPATIBILITY_CONTRACT = True
VLM_PROCESSOR_LEGACY_COMPATIBILITY_ROLE = "opencv_api_and_cached_context_compatibility"

import logging
from typing import Any, Dict, List, Optional

try:
    import cv2
except ImportError:
    cv2 = None  # type: ignore

from .people_list import UNKNOWN
from .processor_follow import ProcessorFollowMixin
from .processor_identity import ProcessorIdentityMixin
from .processor_modes import ProcessorModesMixin
from .processor_stream import ProcessorStreamMixin
from .processor_vlm import ProcessorVlmMixin
from .processor_init import ProcessorInitMixin
from .scene_text import is_person

logger = logging.getLogger("vlm_bridge")


def _create_csrt_tracker() -> Optional[Any]:
    active_cv2 = globals().get("cv2")
    if active_cv2 is None:
        return None
    if hasattr(active_cv2, "TrackerCSRT_create"):
        try:
            return active_cv2.TrackerCSRT_create()
        except Exception:
            pass
    legacy = getattr(active_cv2, "legacy", None)
    if legacy is not None and hasattr(legacy, "TrackerCSRT_create"):
        try:
            return legacy.TrackerCSRT_create()
        except Exception:
            pass
    return None


class VisionProcessor(
    ProcessorInitMixin,
    ProcessorFollowMixin,
    ProcessorIdentityMixin,
    ProcessorVlmMixin,
    ProcessorModesMixin,
    ProcessorStreamMixin,
):
    """Everything about the camera picture.

    Here: who is there (YuNet, SFace, the camera chip), following somebody (CSRT), when the model on the PC looks.
    Another computer may send what it finds to ``/vlm/results`` instead.
    """

    def __init__(self, config: Dict[str, Any]):
        self._init_vision_processor(config)

    def ingest_remote_results(self, objects: List[Dict[str, Any]]) -> Dict[str, Any]:
        if self._follow_active:
            return {"count": 0, "skipped": "follow_active"}

        normalized: List[Dict[str, Any]] = []
        for o in objects:
            if not isinstance(o, dict):
                continue
            label = o.get("label") or o.get("name") or "unknown"
            conf = float(o.get("confidence", o.get("conf", 0.0)) or 0.0)
            bbox = o.get("bbox") or o.get("box") or []
            distance = o.get("distance_m") if o.get("distance_m") is not None else o.get("distance")
            normalized.append(
                {
                    "label": label,
                    "confidence": conf,
                    "bbox": bbox,
                    "distance_m": distance,
                    "name": o.get("name") or UNKNOWN,
                    "emotion": str(o.get("emotion") or o.get("face_emotion") or "").strip(),
                }
            )

        if not self.mode_flags.get("objects", True):
            normalized = [r for r in normalized if str(r.get("label", "")).lower() == "person"]
        if not self.mode_flags.get("people", True):
            normalized = [r for r in normalized if str(r.get("label", "")).lower() != "person"]
        if not self.mode_flags.get("faces", True):
            for item in normalized:
                item["name"] = UNKNOWN

        self._note_picture(self._context_max_age_s)
        placed = [r for r in normalized if is_person(r) and len(r["bbox"]) == 4]
        self.people_watch.told(placed)
        normalized = self._as_allowed(self.people_watch.results()) + [r for r in normalized if r not in placed]
        self.latest_results = normalized
        frame_w, frame_h = self._last_frame_size
        self._tell_gaze(normalized, (frame_h, frame_w))
        self._evaluate_alerts(normalized)
        self._handle_person_interactions(normalized)
        if self.blind_mode_enabled and normalized:
            self._handle_blind_mode(normalized)
        if normalized and self.mode_flags.get("semantic_scene", True):
            self.action_dispatcher.emit_scene(self.semantic, normalized)
        return {"count": len(normalized)}

    def record_chat(self, person: str, text: str, role: str = "assistant") -> None:
        self.memory.append_chat(person, role, text)

    def read_text(self, languages: Optional[List[str]] = None) -> Dict[str, Any]:
        """The writing in the picture, as the camera model reads it."""
        if not self.mode_flags.get("ocr", False):
            return {"ok": False, "error": "ocr_mode_disabled"}
        frame = self._grab_frame()
        if frame is None:
            return {"ok": False, "error": "no_frame_available"}
        text = self.vlm_client.extract_text_ocr(frame, languages=languages) if self.vlm_client is not None else ""
        lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
        return {"ok": True, "text": text or "", "lines": lines, "source": "vlm"}
