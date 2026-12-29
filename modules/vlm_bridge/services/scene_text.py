"""What the robot sees, in the words the language models get. Nothing else puts the picture into words."""
from __future__ import annotations

import time
from collections import Counter
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

from .camera_shot import cells_of_people, changed_cells, thumbnail
from .people_list import UNKNOWN

NOT_SEEING = "Kamera kapalı ya da görüntü gelmiyor: hiçbir şey görülmüyor, orada biri olup olmadığı bilinmiyor."

_RELATIONSHIPS = {"owner": "robotun sahibi", "family": "aileden", "friend": "arkadaş", "known": "tanıdık"}
_SURE = 0.6  # a face that is only just like enough to a known one has 0.5
_OTHER_ROOM_CELLS = 3  # of 768; a cup on the table covers about four
_COMPARE_EVERY_S = 1.0
_SIDES = {"left": "solda", "right": "sağda", "ahead": "tam karşıda"}
_EXPRESSIONS = {
    "joy": "mutlu görünüyor", "sadness": "üzgün görünüyor", "anger": "kızgın görünüyor",
    "surprise": "şaşırmış görünüyor", "fear": "korkmuş görünüyor",
}
_AGES = {"çocuk": "çocuk yaşta görünüyor", "genç": "genç görünüyor"}
# The camera chip names things in English (COCO); only what stands around in a home.
_THINGS = {
    "bicycle": "bisiklet", "cat": "kedi", "dog": "köpek", "bird": "kuş", "backpack": "sırt çantası", "umbrella": "şemsiye",
    "handbag": "el çantası", "tie": "kravat", "suitcase": "bavul", "sports ball": "top", "bottle": "şişe",
    "wine glass": "kadeh", "cup": "bardak", "fork": "çatal", "knife": "bıçak", "spoon": "kaşık", "bowl": "kase",
    "banana": "muz", "apple": "elma", "sandwich": "sandviç", "orange": "portakal", "carrot": "havuç", "pizza": "pizza",
    "cake": "pasta", "chair": "sandalye", "couch": "koltuk", "potted plant": "saksı", "bed": "yatak",
    "dining table": "masa", "toilet": "tuvalet", "tv": "televizyon", "laptop": "dizüstü bilgisayar", "mouse": "fare",
    "remote": "kumanda", "keyboard": "klavye", "cell phone": "telefon", "microwave": "mikrodalga", "oven": "fırın",
    "toaster": "tost makinesi", "sink": "lavabo", "refrigerator": "buzdolabı", "book": "kitap", "clock": "saat",
    "vase": "vazo", "scissors": "makas", "teddy bear": "oyuncak ayı", "hair drier": "saç kurutma makinesi",
    "toothbrush": "diş fırçası",
}


def is_person(result: Dict[str, Any]) -> bool:
    return str(result.get("label") or "").lower() == "person"


def known_things() -> Dict[str, str]:
    """What the camera chip calls the things of a home, and their names."""
    return {"person": "insan", **_THINGS}


def thing_name(label: Any) -> str:
    text = str(label or "").strip()
    return _THINGS.get(text.lower(), text)


def scene_text(
    people: Sequence[Dict[str, Any]],
    things: Sequence[str] = (),
    described: str = "",
    described_ago_s: Optional[float] = None,
    things_then: Sequence[str] = (),
    things_ago_s: Optional[float] = None,
    faceless_ago_s: Optional[float] = None,
) -> str:
    """Who is there and since when, what lies around, and how the scene looked when the model described it.

    ``things_then`` were seen ``things_ago_s`` ago, or else together with the description. ``faceless_ago_s``: the
    camera model saw somebody although no face was found, for who looks down is not "nobody".
    """
    if people:
        parts = [f"Kamerada {len(people)} kişi var."]
    elif faceless_ago_s is not None:
        parts = [f"Kamerada tanınacak bir yüz yok. {_how_long_ago(faceless_ago_s)} yüzü görünmeyen biri vardı."]
    else:
        parts = ["Kamerada şu an kimse görünmüyor."]
    parts += [_about(person) for person in people]
    if things:
        parts.append(f"Görünen eşyalar: {_listed(things)}.")
    if described:
        parts.append(f"{_how_long_ago(described_ago_s or 0.0)} sahne şöyleydi: {described}")
    if things_then and (described or things_ago_s is not None):
        when = "O sırada" if things_ago_s is None else _how_long_ago(things_ago_s)
        parts.append(f"{when} görünen eşyalar: {_listed(things_then)}.")
    return " ".join(parts)


def _listed(things: Sequence[str]) -> str:
    return ", ".join(dict.fromkeys(thing_name(thing) for thing in things))


def _how_long_ago(seconds: float) -> str:
    return "Az önce" if seconds < 5 else f"{_how_long(seconds)} önce"


def _about(person: Dict[str, Any]) -> str:
    details = [
        _SIDES.get(str(person.get("side") or ""), ""),
        _metres(person.get("distance_m")),
        f"{_how_long(person['here_for_s'])}dir burada" if float(person.get("here_for_s") or 0.0) >= 60 else "",
        _age(str(person.get("age_range") or "")),
        _EXPRESSIONS.get(str(person.get("emotion") or ""), ""),
        f"üstünde {person['clothes']}" if person.get("clothes") else "",
    ]
    known = [detail for detail in details if detail]
    return f"{who(person)}: {', '.join(known)}." if known else f"{who(person)}."


def who(person: Dict[str, Any]) -> str:
    name = str(person.get("name") or UNKNOWN)
    if name == UNKNOWN:
        return "Tanınmayan biri"
    relationship = _RELATIONSHIPS.get(str(person.get("relationship") or ""), "")
    doubt = "yüzünden tam emin değil" if float(person.get("confidence") or 0.0) < _SURE else ""
    about = ", ".join(filter(None, (relationship, doubt)))
    return f"{name} ({about})" if about else name


def _metres(distance: Any) -> str:
    return f"{distance:.1f} m uzakta".replace(".", ",", 1) if isinstance(distance, (int, float)) else ""


def _age(age_range: str) -> str:
    return _AGES.get(age_range, f"{age_range} yaşlarında görünüyor" if age_range else "")


def _how_long(seconds: float) -> str:
    return f"{round(seconds)} saniye" if seconds < 60 else f"{round(seconds / 60)} dakika"


class SceneWatch:
    """Says when the camera shows something else than what was described last: other people, or later another room."""

    def __init__(self, settle_s: float = 2.0, room_after_s: float = 180.0) -> None:
        self.settle_s, self.room_after_s = settle_s, room_after_s
        self._room: Optional[Tuple[Any, Any]] = None  # how it looked when it was described, and where people were
        self._described_at = self._compared_at = float("-inf")
        self._room_changed_at: Optional[float] = None
        self._now: FrozenSet[Tuple[Any, int]] = frozenset()
        self._since = float("-inf")
        self._described: Optional[FrozenSet[Tuple[Any, int]]] = None

    def is_new(self, results: List[Dict[str, Any]], now: Optional[float] = None, frame: Any = None) -> bool:
        """True once a change has lasted a moment; something that flickers is no change."""
        now = time.monotonic() if now is None else now
        shown = frozenset(Counter((r.get("label"), r.get("name")) for r in results).items())
        if shown != self._now:
            self._now, self._since = shown, now
        if now - self._since < self.settle_s:
            return False
        return self._now != self._described or (frame is not None and self._other_room(results, now, frame))

    def _other_room(self, results: List[Dict[str, Any]], now: float, frame: Any) -> bool:
        """Something was put down or taken away; that somebody moves does not count."""
        if self._room is None or now - self._described_at < self.room_after_s:
            return False
        if now - self._compared_at >= _COMPARE_EVERY_S:
            self._compared_at = now
            (then, people_then), (thumb, people) = self._room, _room(results, frame)
            other = changed_cells(thumb, then, without=people | people_then) >= _OTHER_ROOM_CELLS
            self._room_changed_at = (self._room_changed_at or now) if other else None
        return self._room_changed_at is not None and now - self._room_changed_at >= self.settle_s

    @property
    def shown(self) -> FrozenSet[Tuple[Any, int]]:
        return self._now

    def described(
        self, shown: FrozenSet[Tuple[Any, int]], results: Sequence[Dict[str, Any]] = (), frame: Any = None,
        now: Optional[float] = None,
    ) -> None:
        self._described = shown
        self._room = _room(results, frame) if frame is not None else None
        self._described_at, self._room_changed_at = time.monotonic() if now is None else now, None


def _room(results: Sequence[Dict[str, Any]], frame: Any) -> Tuple[Any, Any]:
    boxes = [r["bbox"] for r in results if is_person(r) and len(r.get("bbox") or []) == 4]
    return thumbnail(frame), cells_of_people(boxes, frame)


__all__ = ["NOT_SEEING", "SceneWatch", "is_person", "scene_text", "thing_name", "who"]
