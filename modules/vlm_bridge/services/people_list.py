"""Who is in front of the camera: one list for the whole robot.

Every picture brings faces (YuNet) and, when the camera chip works, whole bodies. The list decides which of them is
somebody it already knows of, so a person stays the same one while they move, look aside for a moment or are missed
in a single picture. Only faces give names, and several looks have to agree on one.
"""
from __future__ import annotations

import math
import threading
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

Box = Tuple[int, int, int, int]
UNKNOWN = "Unknown"

DEFAULTS: Dict[str, Any] = {
    "gone_after_s": 2.0,
    "decide_within_s": 0.8,
    "looks": 5,
    "looks_to_agree": 2,
    "look_again_s": 2.0,
    "expression_lasts_s": 30,
    "face_height_m": 0.24,
    "body_height_m": 1.7,
}
_REACH = 1.5  # widths of the face; a person hardly moves further between two pictures
_REACH_PER_S = 2.0


def middle(box: Box) -> Tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def overlap(one: Box, other: Box) -> float:
    """Shared part of the two boxes together, 0-1."""
    width = min(one[2], other[2]) - max(one[0], other[0])
    height = min(one[3], other[3]) - max(one[1], other[1])
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    return shared / (_area(one) + _area(other) - shared)


def _area(box: Box) -> int:
    return (box[2] - box[0]) * (box[3] - box[1])


def _belongs(face: Box, body: Box) -> bool:
    """The face is where the head of this body has to be."""
    x, y = middle(face)
    return body[0] <= x <= body[2] and body[1] <= y <= body[1] + 0.5 * (body[3] - body[1])


def metres_away(box: Box, frame_shape: Sequence[int], hfov_deg: float, real_height_m: float) -> Optional[float]:
    """Distance of something whose real height is known; None when the edge of the picture cuts it off."""
    height, width = frame_shape[:2]
    if box[3] <= box[1] or box[1] <= 1 or box[3] >= height - 1:
        return None
    focal_px = width / (2 * math.tan(math.radians(hfov_deg) / 2))
    return round(real_height_m * focal_px / (box[3] - box[1]), 2)


@dataclass
class Sighting:
    """One person in one picture."""

    face: Optional[Box] = None
    body: Optional[Box] = None
    raw_face: Any = None  # what SFace needs to straighten the face
    confidence: float = 0.0
    distance_m: Optional[float] = None

    @property
    def box(self) -> Box:
        box = self.face or self.body
        assert box is not None
        return box


@dataclass
class Person:
    """Somebody who is there, or was a moment ago."""

    track_id: int
    seen: Sighting
    first_seen: float
    last_seen: float
    name: str = UNKNOWN
    certainty: float = 0.0
    looks: Deque[Tuple[str, float]] = field(default_factory=lambda: deque(maxlen=5))
    look_at: float = 0.0
    announced_as: str = ""
    person_id: str = ""
    relationship: str = "unknown"
    recognition_level: int = 0
    card: Dict[str, str] = field(default_factory=dict)  # age_range, emotion, clothes: how the model describes them
    card_at: float = 0.0

    @property
    def known(self) -> bool:
        return self.name != UNKNOWN

    def as_result(self, now: float, expression_lasts_s: float = 30.0) -> Dict[str, Any]:
        fresh = self.card and now - self.card_at <= expression_lasts_s
        return {
            "label": "person",
            "track_id": self.track_id,
            "name": self.name,
            "confidence": round(self.certainty if self.known else self.seen.confidence, 3),
            "bbox": list(self.seen.box),
            "distance_m": self.seen.distance_m,
            "emotion": self.card.get("emotion", "") if fresh else "",
            "age_range": self.card.get("age_range", ""),
            "clothes": self.card.get("clothes", ""),
            "person_id": self.person_id,
            "relationship": self.relationship,
            "recognition_level": self.recognition_level,
            "here_for_s": round(now - self.first_seen, 1),
            "seen_ago_s": round(now - self.last_seen, 1),
            "tracked": False,
        }


class PeopleList:
    """``update`` takes what one picture shows; ``here`` is the answer to "who is there?"."""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self._people: List[Person] = []
        self._next_id = 1
        self._lock = threading.RLock()

    # -- one picture ---------------------------------------------------------------------
    def update(
        self, sightings: Sequence[Sighting], now: float, camera_moved: Tuple[float, float] = (0.0, 0.0)
    ) -> List[Person]:
        """The people in this picture. ``camera_moved``: how far the head turned since the last one, in pixels."""
        with self._lock:
            if any(camera_moved):
                for person in self._people:
                    person.seen = _shifted(person.seen, camera_moved)
            pairs = self._match(sightings, now)
            present = []
            for index, sighting in enumerate(sightings):
                person = pairs.get(index) or self._arrives(sighting, now)
                person.seen, person.last_seen = sighting, now
                present.append(person)
            return present

    def _match(self, sightings: Sequence[Sighting], now: float) -> Dict[int, Person]:
        """The nearest pairs first, everybody once."""
        far = [
            (away, index, person)
            for index, sighting in enumerate(sightings)
            for person in self._people
            if (away := _how_far(sighting, person, now)) is not None
        ]
        pairs: Dict[int, Person] = {}
        taken: set[int] = set()
        for _away, index, person in sorted(far, key=lambda pair: pair[0]):
            if index not in pairs and person.track_id not in taken:
                pairs[index] = person
                taken.add(person.track_id)
        return pairs

    def _arrives(self, sighting: Sighting, now: float) -> Person:
        person = Person(self._next_id, sighting, now, now, looks=deque(maxlen=int(self.cfg["looks"])))
        self._next_id += 1
        self._people.append(person)
        return person

    # -- names ---------------------------------------------------------------------------
    def vote(self, person: Person, name: str, certainty: float, now: float) -> None:
        """One look at the face. A name counts once more than half of the last looks agree on it."""
        with self._lock:
            person.looks.append((name, certainty))
            best, count = Counter(seen for seen, _ in person.looks).most_common(1)[0]
            if count * 2 > len(person.looks) and count >= int(self.cfg["looks_to_agree"]):
                if best != person.name:
                    person.person_id, person.relationship, person.recognition_level = "", "unknown", 0
                    if person.known:  # somebody else stands there now; nothing told about the other one fits
                        person.card, person.card_at, person.first_seen = {}, 0.0, now
                person.name = best
                certain = [value for seen, value in person.looks if seen == best]
                person.certainty = sum(certain) / len(certain)
            agreed = name == person.name and count >= int(self.cfg["looks_to_agree"])
            person.look_at = now + float(self.cfg["look_again_s"]) if agreed else now

    def forget_looks(self) -> None:
        with self._lock:
            for person in self._people:
                person.looks.clear()
                person.look_at = 0.0

    def decided(self, person: Person, now: float) -> bool:
        """Whether it may be said who this is; a face that is turned away is not waited for."""
        enough = len(person.looks) >= int(self.cfg["looks_to_agree"]) and person.look_at > person.first_seen
        return person.known or enough or now - person.first_seen >= float(self.cfg["decide_within_s"])

    # -- who is there ----------------------------------------------------------------------
    def here(self, now: float) -> List[Person]:
        """Everybody who is there, the nearest first. Somebody who was missed for a moment has not left."""
        with self._lock:
            there = [p for p in self._people if not self._gone(p, now) and self.decided(p, now)]
        return sorted(there, key=lambda p: _area(p.seen.box), reverse=True)

    def pop_gone(self, now: float) -> List[Person]:
        """People who left; each is returned once."""
        with self._lock:
            gone = [p for p in self._people if self._gone(p, now)]
            self._people = [p for p in self._people if not self._gone(p, now)]
        return gone

    def clear(self) -> None:
        """The camera is off: nobody left, the robot just sees nothing."""
        with self._lock:
            self._people = []

    def results(self, now: float) -> List[Dict[str, Any]]:
        return [person.as_result(now, float(self.cfg["expression_lasts_s"])) for person in self.here(now)]

    def _gone(self, person: Person, now: float) -> bool:
        return now - person.last_seen > float(self.cfg["gone_after_s"])


def merge(faces: Sequence[Sighting], bodies: Sequence[Sighting]) -> List[Sighting]:
    """A face and the body under it are one person."""
    free = list(bodies)
    people = []
    for face in faces:
        assert face.face is not None
        body = next((b for b in free if b.body is not None and _belongs(face.face, b.body)), None)
        if body is not None:
            free.remove(body)
        people.append(Sighting(face.face, body.body if body else None, face.raw_face, face.confidence, face.distance_m))
    return people + free


def _shifted(seen: Sighting, by: Tuple[float, float]) -> Sighting:
    def move(box: Optional[Box]) -> Optional[Box]:
        if box is None:
            return None
        dx, dy = int(by[0]), int(by[1])
        return box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy

    return Sighting(move(seen.face), move(seen.body), None, seen.confidence, seen.distance_m)


def _how_far(sighting: Sighting, person: Person, now: float) -> Optional[float]:
    """How little the two look like the same person (0 = no difference); None when they cannot be."""
    last = person.seen
    if sighting.face and last.face:
        size = max(sighting.face[2] - sighting.face[0], last.face[2] - last.face[0])
        away = math.dist(middle(sighting.face), middle(last.face)) / max(1, size)
        return away if away <= _REACH + _REACH_PER_S * (now - person.last_seen) else None
    if sighting.body and last.body:
        shared = overlap(sighting.body, last.body)
        return 1 - shared if shared > 0.2 else None
    face, body = sighting.face or last.face, sighting.body or last.body
    return 0.5 if face and body and _belongs(face, body) else None


__all__ = ["Person", "PeopleList", "Sighting", "UNKNOWN", "merge", "metres_away"]
