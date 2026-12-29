"""What is around: "what is in my hand?", "what is on my right?".

The camera model first writes down everything in a sharp picture, and the answer is made from that list. Asked for the
answer at once it said "I cannot see it" about a cup in the hand, and it mixed up right and left (measured 2026-12-29).
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

from .camera_shot import take_shot
from .scene_text import scene_text
from .things_text import things_text

_DEFAULTS: Dict[str, Any] = {"dark_below": 12, "remembers_s": 600, "most_things": 12, "somebody_lasts_s": 45}
_NOTHING_SEEN = {
    "no_picture": "Kamera kapalı ya da görüntü gelmiyor, şu an hiçbir şey görülmüyor.",
    "dark": "Ortam çok karanlık, kamera hiçbir şey seçemiyor.",
    "no_answer": "Görüntü modeli şu an cevap vermiyor, bakılamadı.",
}


class Surroundings:
    """``look`` answers a person; ``known`` tells what was seen last, by whoever looked."""

    def __init__(self, cfg: Optional[Dict[str, Any]], processor: Any) -> None:
        self.cfg = {**_DEFAULTS, **(cfg or {})}
        self.processor = processor
        self._names: List[str] = []
        self._seen_at = self._faceless_at = float("-inf")

    def look(self, question: str) -> Dict[str, Any]:
        """Look now. ``text`` is what is there, ``answer`` also says who."""
        shot, reason = take_shot(self.processor, self.cfg["dark_below"])
        client = self.processor.vlm_client
        seen = client.list_things(shot.frame, question) if shot is not None and client is not None else None
        if shot is None or seen is None:
            reason = reason or "no_answer"
            return {"ok": False, "reason": reason, "text": _NOTHING_SEEN[reason], "answer": _NOTHING_SEEN[reason]}
        seen["things"] = seen["things"][: int(self.cfg["most_things"])]
        self.saw([thing["name"] for thing in seen["things"]] + ([seen["held"]] if seen["held"] else []), shot.taken_at)
        people = self.processor.people_in(shot.frame)
        self.saw_somebody(bool(seen["person"]) and not people, shot.taken_at)
        text = things_text(seen, people, question)
        who = scene_text(people, faceless_ago_s=self.faceless_ago_s())
        return {"ok": True, "reason": "", "text": text, "answer": f"{who} {text}", "seen": seen}

    def saw(self, names: List[str], seen_at: float) -> None:
        """Whoever looked last tells what there was."""
        self._names, self._seen_at = names, seen_at

    def saw_somebody(self, without_face: bool, seen_at: float) -> None:
        """Whether the camera model saw a person whose face was not found."""
        self._faceless_at = seen_at if without_face else float("-inf")

    def faceless_ago_s(self) -> Optional[float]:
        ago_s = time.time() - self._faceless_at
        return ago_s if ago_s <= float(self.cfg["somebody_lasts_s"]) else None

    def known(self) -> Tuple[List[str], float]:
        """The things seen last and how many seconds ago; nothing when that is too long ago."""
        ago_s = time.time() - self._seen_at
        return (self._names, ago_s) if ago_s <= float(self.cfg["remembers_s"]) else ([], ago_s)


__all__ = ["Surroundings"]
