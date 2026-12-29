"""When the model on the PC looks at the picture, and what the robot sees in one piece."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from modules.common.failure_log import note_failure

from .model_gate import NEW_PERSON, QUESTION, SCENE, ModelGate
from .people_list import Person
from .people_watch import PeopleWatch, cut_out
from .scene_text import SceneWatch, is_person, scene_text
from .surroundings import Surroundings
from .vision_client import without_gender
from .vision_event_bus import EVENT_SCENE_CHANGED, EVENT_VLM_RESULT_READY
from .visual_context import PersonContext, VisionFrameContext, VisualContextCache, compute_importance

logger = logging.getLogger("vlm_bridge.vlm")


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class ProcessorVlmMixin:
    """Newcomers and changes are shown to the model; its words and the lists together are the scene."""

    people_watch: PeopleWatch
    scene_watch: SceneWatch
    model_gate: ModelGate
    surroundings: Surroundings
    vlm_client: Optional[Any]
    event_bus: Optional[Any]
    visual_context_cache: VisualContextCache
    latest_results: List[Dict[str, Any]]
    _context_max_age_s: float
    _described_lasts_s: float
    _look: Optional[threading.Thread] = None
    _sees_until: float = 0.0

    # -- does it see anything? -------------------------------------------------------------
    def _note_picture(self, lasts_s: float) -> None:
        self._sees_until = time.monotonic() + lasts_s

    def sees(self) -> bool:
        """False while no picture arrives: then nobody can say who is there."""
        return time.monotonic() < self._sees_until

    # -- looks the robot takes for itself ----------------------------------------------------
    def _maybe_look(self, frame: Any, results: List[Dict[str, Any]]) -> None:
        """Show the model somebody who has just come, or else the scene when it has changed."""
        changed = self.scene_watch.is_new(results, frame=frame)
        if self._look is not None and self._look.is_alive():
            return
        if self.vlm_client is None:
            return
        newcomer = self.people_watch.not_described()
        if newcomer is not None and self.model_gate.may_look(NEW_PERSON):
            self._in_background(self._describe_person, newcomer, cut_out(frame, newcomer.seen))
        elif changed and self.model_gate.may_look(SCENE):
            self._in_background(self._look_at_change)

    def _in_background(self, act: Callable[..., None], *args: Any) -> None:
        def run() -> None:
            try:
                act(*args)
            except Exception as exc:
                note_failure("a look at the scene", exc, logger)

        self._look = threading.Thread(target=run, name="vlm-look", daemon=True)
        self._look.start()

    def _describe_person(self, person: Person, picture: Any) -> None:
        assert self.vlm_client is not None
        card = self.vlm_client.describe_person(picture)
        if card is None:
            return
        self.people_watch.described(person, card)
        certainty = float(self.people_watch.cfg["expression_certainty"])
        self._publish_face_emotion_event(str(person.track_id), person.name, card["emotion"], certainty)  # type: ignore[attr-defined]

    def _look_at_change(self) -> None:
        if not self._describe_scene(SCENE) or self.event_bus is None:
            return
        news = {"context": self.get_latest_visual_context(), "reason": "scene_change"}
        self.event_bus.publish(EVENT_SCENE_CHANGED, news)
        self.event_bus.publish(EVENT_VLM_RESULT_READY, news)

    # -- the whole scene -------------------------------------------------------------------
    def refresh_visual_context(self, reason: str = QUESTION) -> Optional[Dict[str, Any]]:
        """Look again now; when the model does not answer, what is known already."""
        self._describe_scene(reason)
        return self.get_latest_visual_context()

    def _describe_scene(self, reason: str) -> bool:
        frame = self._grab_frame()  # type: ignore[attr-defined]
        if frame is None:
            return False
        shown, results = self.scene_watch.shown, list(self.latest_results)
        described = self._ask_model(frame, reason)
        if described is None:
            return False
        described = {**described, "summary": without_gender(str(described.get("summary") or ""))}
        self.surroundings.saw_somebody(bool(described.get("people")) and not any(map(is_person, results)), time.time())
        self.update_visual_context(described, is_user_question=reason == QUESTION)
        self.scene_watch.described(shown, results, frame)
        return True

    def _ask_model(self, frame: Any, reason: str) -> Optional[Dict[str, Any]]:
        answer = self.vlm_client.analyze_frame(frame, reason=reason) if self.vlm_client is not None else None
        if not answer or not answer.get("summary"):
            return None
        return {
            "summary": str(answer["summary"]),
            "objects": _dicts(answer.get("objects")),
            "hazards": _dicts(answer.get("hazards")),
            "interesting_events": list(answer.get("interesting") or []),
            "recommended_focus": dict(answer.get("recommended_focus") or {}),
            "raw_vlm_observation": str(answer.get("raw_text") or ""),
            "persona_interpretation": str(answer["summary"]),
        }

    def update_visual_context(self, context: Optional[Dict[str, Any]], *, is_user_question: bool = False) -> None:
        """Remember how the scene was described. Who is there comes from the people list, not from the model."""
        if context is None:
            return
        known = {name: context[name] for name in _DESCRIBED if name in context}
        people = [PersonContext.from_dict(p) for p in context.get("people") or self._people_here()]
        described = VisionFrameContext(timestamp=str(context.get("timestamp") or utc_iso()), people=people, **known)
        derived = compute_importance(described, is_user_question=is_user_question, is_scene_change=True)
        described.importance_score = max(float(context.get("importance_score") or 0.0), derived)
        self.visual_context_cache.update(described)

    # -- what the robot sees, for everybody who asks -------------------------------------------
    def get_latest_visual_context(self) -> Optional[Dict[str, Any]]:
        """Who and what is there now, with the last description and one text of it all; None without a picture."""
        if not self.sees():
            return None
        described, ago_s = self._last_description()
        still_so = described is not None and ago_s <= self._context_max_age_s
        people = self._people_here()
        things = [r for r in self.latest_results if not is_person(r)]
        view = described if described is not None else VisionFrameContext()
        listed, listed_ago_s = self.surroundings.known()
        newer = bool(listed) and (described is None or listed_ago_s <= ago_s)
        current = compute_importance(
            VisionFrameContext(people=[PersonContext.from_dict(p) for p in people], hazards=view.hazards if still_so else []),
            is_follow_active=bool(getattr(self, "_follow_active", False)),
        )
        return {
            **view.to_dict(),
            "timestamp": utc_iso(),
            "people": people,
            "objects": things + view.objects,
            "hazards": view.hazards if still_so else [],
            "importance_score": max(current, view.importance_score) if still_so else current,
            "text": scene_text(
                people, _labels(things), view.summary, ago_s,
                listed if newer else _labels(view.objects), listed_ago_s if newer else None,
                self.surroundings.faceless_ago_s(),
            ),
            "described_ago_s": round(ago_s, 1) if described is not None else None,
        }

    def _people_here(self) -> List[Dict[str, Any]]:
        return [r for r in self.latest_results if is_person(r)]

    def _last_description(self) -> Tuple[Optional[VisionFrameContext], float]:
        ago_s = self.visual_context_cache.age_s
        described = self.visual_context_cache.get_latest() if ago_s <= self._described_lasts_s else None
        return described, ago_s


_DESCRIBED = (
    "summary", "objects", "hazards", "interesting_events", "recommended_focus", "raw_vlm_observation",
    "persona_interpretation",
)


def _dicts(items: Any) -> List[Dict[str, Any]]:
    """The model writes lists of objects, but sometimes only their names."""
    return [item if isinstance(item, dict) else {"label": str(item)} for item in items or []]


def _labels(things: List[Dict[str, Any]]) -> List[str]:
    return [str(thing.get("label") or thing.get("name")) for thing in things if thing.get("label") or thing.get("name")]


__all__ = ["ProcessorVlmMixin"]
