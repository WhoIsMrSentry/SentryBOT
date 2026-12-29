"""Was it Turkish? Two recognisers that write the same Turkish words have heard Turkish.

The English service writes English words whatever it hears ("the top hits on the back" for "GitHub hesabına bak"),
so its text alone proves nothing. The small Turkish model on the robot is the witness: for Turkish it writes what the
Turkish service writes, for English both write different nonsense and the model is not sure of its own.
"""
from __future__ import annotations

from difflib import SequenceMatcher
from typing import Callable

from modules.cognitive_memory.services.text_utils import tr_lower
from modules.voice.speech.services.local_stt import LocalConfig, LocalText


def _letters(text: str) -> str:
    return "".join(ch for ch in tr_lower(text) if ch.isalnum())


def likeness(one: str, other: str) -> float:
    """0 to 1; spaces, capitals and punctuation do not count."""
    return SequenceMatcher(None, _letters(one), _letters(other), autojunk=False).ratio()


class SecondOpinion:
    """What the local model says about a text of the Turkish service."""

    def __init__(self, heard: Callable[[], LocalText], cfg: LocalConfig) -> None:
        """`heard` gives the local text as far as it is there; an empty one leaves everything open."""
        self._heard, self._cfg = heard, cfg

    def confirms(self, text: str) -> bool:
        own = self._heard()
        return own.confidence >= self._cfg.usable and likeness(own.text, text) >= self._cfg.agrees

    def doubts(self, text: str) -> bool:
        own = self._heard()
        return bool(own.text) and own.confidence < self._cfg.usable and likeness(own.text, text) < self._cfg.agrees


__all__ = ["SecondOpinion", "likeness"]
