"""Looks for people in every camera picture and tells the others who came and who left."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .people_list import UNKNOWN, Box, PeopleList, Person, Sighting, merge, metres_away
from .person_identity import OWNER_LEVEL
from .vision_event_bus import EVENT_NEW_PERSON, EVENT_OWNER_SEEN, EVENT_PERSON_LOST, EVENT_PERSON_SEEN

DEFAULTS: Dict[str, Any] = {
    "min_face_px": 36,
    "visit_gap_s": 300,
    "look_closely_every_s": 1.5,
    "enroll_pictures": 6,
    "enroll_every_s": 0.35,
    "expression_certainty": 0.8,
}


class PeopleWatch:
    """The only place that decides who is there. ``list`` holds the answer between two pictures."""

    def __init__(
        self,
        cfg: Optional[Dict[str, Any]] = None,
        *,
        faces: Any = None,
        identity: Any = None,
        publish: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        hfov_deg: float = 66.0,
    ) -> None:
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.list = PeopleList(cfg)
        self.faces, self.identity = faces, identity
        self.on_recognised: List[Callable[[str, float], None]] = []  # name and certainty, at every look that agrees
        self._publish = publish or (lambda _event, _data: None)
        self._hfov_deg = hfov_deg
        self._looked_closely_at = float("-inf")
        self._seen_at: Dict[str, float] = {}
        self._lock = threading.RLock()

    # -- one picture ---------------------------------------------------------------------
    def look(
        self,
        frame: Any,
        bodies: Sequence[Box] = (),
        camera_moved: Tuple[float, float] = (0.0, 0.0),
        now: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """The people in this picture; ``bodies`` are the person boxes of the camera chip, if it works."""
        now = time.monotonic() if now is None else now
        closely = now - self._looked_closely_at >= float(self.cfg["look_closely_every_s"])
        if closely:
            self._looked_closely_at = now
        seen = merge(self._faces_in(frame, closely), [self._body(box, frame.shape) for box in bodies])
        with self._lock:
            present = self.list.update(seen, now, camera_moved)
            self._recognise(frame, present, now)
            self._tell(now)
            return [person.as_result(now) for person in present]

    def glance(self, frame: Any) -> List[Dict[str, Any]]:
        """Who is in a single picture, without remembering it."""
        now, people = time.monotonic(), []
        for face in self._faces_in(frame, closely=True):
            name, certainty = self._name_of(frame, face)
            people.append(Person(0, face, now, now, name=name, certainty=certainty).as_result(now))
        return people

    def told(self, items: Sequence[Dict[str, Any]], now: Optional[float] = None) -> None:
        """What another computer found in the picture; it recognises the faces itself."""
        now = time.monotonic() if now is None else now
        people = [item for item in items if len(item.get("bbox") or []) == 4]
        seen = [Sighting(face=_box(p["bbox"]), confidence=float(p.get("confidence") or 0.0), distance_m=p.get("distance_m"))
                for p in people]
        with self._lock:
            for person, item in zip(self.list.update(seen, now), people):
                for _ in range(int(self.list.cfg["looks_to_agree"])):
                    self.list.vote(person, str(item.get("name") or UNKNOWN), float(item.get("confidence") or 0.0), now)
                if item.get("emotion"):
                    person.card, person.card_at = {**person.card, "emotion": str(item["emotion"])}, now
            self._tell(now)

    def not_described(self, now: Optional[float] = None) -> Optional[Person]:
        """Somebody who is in the newest picture and whom the model has not looked at yet."""
        now = time.monotonic() if now is None else now
        return next((p for p in self.list.here(now) if not p.card_at and now - p.last_seen < 0.5), None)

    def described(self, person: Person, card: Dict[str, str], now: Optional[float] = None) -> None:
        """What the model said about somebody who has just come."""
        person.card, person.card_at = dict(card), time.monotonic() if now is None else now

    def camera_off(self) -> None:
        """Nobody left: the robot just does not see anything any more."""
        self.list.clear()

    def results(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        """Everybody who is there, the nearest first."""
        return self.list.results(time.monotonic() if now is None else now)

    def look_again(self) -> None:
        """A face was learned: everybody is looked at anew."""
        self.list.forget_looks()

    # -- faces ---------------------------------------------------------------------------
    def _faces_in(self, frame: Any, closely: bool) -> List[Sighting]:
        if self.faces is None:
            return []
        height_m = float(self.list.cfg["face_height_m"])
        return [
            Sighting(
                face=(box := _box(found["bbox"])),
                raw_face=found.get("raw_face"),
                confidence=float(found.get("confidence") or 0.0),
                distance_m=metres_away(box, frame.shape, self._hfov_deg, height_m),
            )
            for found in self.faces.find_faces(frame, closely)
        ]

    def _body(self, box: Box, shape: Sequence[int]) -> Sighting:
        distance = metres_away(box, shape, self._hfov_deg, float(self.list.cfg["body_height_m"]))
        return Sighting(body=box, confidence=0.5, distance_m=distance)

    def _name_of(self, frame: Any, seen: Sighting) -> Tuple[str, float]:
        if self.faces is None or seen.raw_face is None:
            return UNKNOWN, 0.0
        return self.faces.identify_face_with_score(frame, raw_face=seen.raw_face)

    def _recognise(self, frame: Any, present: Sequence[Person], now: float) -> None:
        """Look at one face per picture, the one that has waited longest; this takes twice as long as finding it."""
        if self.faces is None or not self.faces.known_face_names:
            return
        waiting = [p for p in present if p.look_at <= now and self._large_enough(p.seen)]
        if not waiting:
            return
        person = min(waiting, key=lambda p: p.look_at)
        name, certainty = self._name_of(frame, person.seen)
        self.list.vote(person, name, certainty, now)
        if person.known and person.name == name:
            self._know(person, self.identity.get_person(name) if self.identity is not None else None)
            for told in self.on_recognised:
                told(name, person.certainty)

    def _large_enough(self, seen: Sighting) -> bool:
        return seen.raw_face is not None and seen.face is not None and seen.face[2] - seen.face[0] >= self.cfg["min_face_px"]

    # -- telling the others ----------------------------------------------------------------
    def _tell(self, now: float) -> None:
        for person in self.list.here(now):
            if person.announced_as != person.name:
                person.announced_as = person.name
                self._introduce(person, now)
            if person.known:
                self._seen_at[person.name] = now
        for person in self.list.pop_gone(now):
            if person.announced_as:
                self._publish(EVENT_PERSON_LOST, {"name": person.name, "track_id": person.track_id})

    def _introduce(self, person: Person, now: float) -> None:
        """Once for every arrival, and again when it turns out who it is."""
        first_time = False
        if person.known and self.identity is not None:
            visit = now - self._seen_at.get(person.name, float("-inf")) >= float(self.cfg["visit_gap_s"])
            record = self.identity.recognize(name=person.name, confidence=person.certainty, visit=visit)
            self._know(person, record)
            first_time = visit and record.seen_count <= 1
        about = {
            "name": person.name,
            "track_id": person.track_id,
            "confidence": round(person.certainty, 3),
            "distance_m": person.seen.distance_m,
            "person_id": person.person_id,
            "relationship": person.relationship,
        }
        self._publish(EVENT_PERSON_SEEN, about)
        if person.recognition_level >= OWNER_LEVEL:
            self._publish(EVENT_OWNER_SEEN, about)
        elif first_time:
            self._publish(EVENT_NEW_PERSON, about)

    @staticmethod
    def _know(person: Person, record: Any) -> None:
        if record is not None:
            person.person_id = str(record.person_id)
            person.relationship = str(record.relationship)
            person.recognition_level = int(record.recognition_level)


def cut_out(frame: Any, seen: Sighting) -> Any:
    """The part of the picture with this person: the face and what they wear."""
    x1, y1, x2, y2 = seen.box
    wide, high = x2 - x1, y2 - y1
    if seen.face:
        x1, y1, x2, y2 = x1 - 1.5 * wide, y1 - 0.6 * high, x2 + 1.5 * wide, y2 + 3 * high
    height, width = frame.shape[:2]
    return frame[max(0, int(y1)):min(height, int(y2)), max(0, int(x1)):min(width, int(x2))].copy()


def _box(values: Sequence[Any]) -> Box:
    x1, y1, x2, y2 = (int(float(value)) for value in values)
    return x1, y1, x2, y2


__all__ = ["PeopleWatch", "cut_out"]
