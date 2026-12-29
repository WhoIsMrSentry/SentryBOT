"""Sentences that are an order for the robot itself: "sus", "sistemi kapat", "evet". Nothing longer counts."""
from __future__ import annotations

import re
from typing import Iterable, Optional, Set, Tuple

# Speech recognition does not always write the Turkish letters, so compare without them.
_PLAIN = str.maketrans("çğıöşüÇĞIİÖŞÜ", "cgiosucgiiosu")


def _words(text: str) -> Tuple[str, ...]:
    return tuple(re.findall(r"[^\W\d_]+", str(text or "").translate(_PLAIN).lower()))


class ShortCommands:
    """`ShortCommands(filler, quiet=[...], talk=[...]).meaning("Tamam, sus lütfen")` is "quiet"."""

    def __init__(self, filler: Optional[Iterable[str]] = None, **phrases: Optional[Iterable[str]]) -> None:
        self._filler: Set[str] = {word for phrase in filler or [] for word in _words(phrase)}
        self._meanings = {self._core(phrase): name for name, wanted in phrases.items() for phrase in wanted or []}

    def _core(self, text: str) -> Tuple[str, ...]:
        words = _words(text)
        return tuple(word for word in words if word not in self._filler) or words  # "tamam" can be an answer

    def meaning(self, text: str) -> str:
        """The name of the list the sentence is on, give or take the filler words; otherwise an empty string."""
        return self._meanings.get(self._core(text), "")


__all__ = ["ShortCommands"]
