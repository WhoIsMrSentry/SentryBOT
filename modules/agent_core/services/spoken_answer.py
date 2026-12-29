"""How much of an answer is said at once. An answer is heard, not read: without a limit two of them took 40 seconds."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from .tool_picker import fold

_GO_ON = re.compile(r"\b(?:devam|evet|olur|tamam|go on|continue|yes|sure|ok(?:ay)?)\b")


class SpokenAnswer:
    """`rule()` asks the model for a short answer; `most_words()` is where it ends when the model does not listen."""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        cfg = self._cfg = dict(cfg) if isinstance(cfg, dict) else {}
        self.sentences = int(cfg.get("sentences") or 0)
        self._short = int(cfg.get("max_words") or 0)
        self._long = max(self._short, int(cfg.get("long_max_words") or 0))
        self._long_for = tuple(fold(str(word)) for word in cfg.get("long_for") or ())
        self._offer = {str(k): str(v) for k, v in (cfg.get("go_on") or {}).items()}
        self._last = self._short

    def change(self, name: str, value: Any) -> Dict[str, Any]:
        """Another limit while the robot runs; `name` as in the configuration."""
        self.__init__({**self._cfg, name: value})  # type: ignore[misc]
        return {name: value}

    def rule(self) -> str:
        if not self.sentences:
            return ""
        return (
            f"SPOKEN ANSWER: People hear your answer, they do not read it. Use one to {self.sentences} short sentences "
            "of plain speech, no lists, no headings, no markdown. Do not end with an offer of more help; only when you "
            "left something important out, ask in their language if you should go on. A story, a poem or something they "
            "want in full may be longer. This is only about what you say: when a question needs a tool, call the tool "
            "first, as always."
        )

    def most_words(self, question: str) -> int:
        """0: no limit. "Devam et" goes on in the size of the answer it belongs to."""
        words = re.findall(r"\w+", fold(question))
        if any(word.startswith(self._long_for) for word in words if self._long_for):
            self._last = self._long
        elif len(words) > 3 or not _GO_ON.search(" ".join(words)):
            self._last = self._short
        return self._last

    def offer(self, language: str) -> str:
        return self._offer.get("en" if str(language).startswith("en") else "tr", "")


__all__ = ["SpokenAnswer"]
