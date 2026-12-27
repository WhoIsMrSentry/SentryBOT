"""What one turn says aloud while the model is still writing."""
from __future__ import annotations

import re
from functools import partial
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Set, Tuple

from .empty_promises import empty_promise

Words = Tuple[str, ...]


class TurnSpeech:
    """Numbers the sentences of all steps, leaves out repeats, holds back what is not true and ends what gets too long."""

    def __init__(
        self,
        say: Optional[Callable[[str, int], None]],
        used: List[Dict[str, Any]],
        *,
        asked: str = "",
        spoke_itself: Callable[[List[Dict[str, Any]]], bool],
        most_words: int = 0,
        offer: Callable[[str], str] = lambda _sentence: "",
    ) -> None:
        self._say, self._used, self._spoke_itself = say, used, spoke_itself
        self.asked, self._most_words, self._offer = asked, most_words, offer
        self._said: Set[Words] = set()
        self._count = self._index = 0
        self._held: List[str] = []
        self.checks = True  # until the model was told once that nothing had happened
        self.offered = ""  # "Devam edeyim mi?", once the answer was ended because of its length

    def for_step(self) -> Optional[Callable[[str, int], Optional[bool]]]:
        """The callback for one request to the model; None when a tool has already spoken."""
        self._held = []
        if self._say is None or self._spoke_itself(self._used):
            return None
        return partial(self._speak, frozenset(self._said))

    def _speak(self, said_before: FrozenSet[Words], sentence: str, _step_index: int = 0) -> Optional[bool]:
        """False: this is enough, the model can stop. After a tool it likes to repeat what it said before it."""
        words = tuple(re.findall(r"\w+", sentence.lower()))
        if words and (words in said_before or (len(words) > 3 and words[1:] in said_before)):  # "Please, ..."
            return None
        if self._held or (self.checks and empty_promise(sentence, self._used, self.asked)):
            self._held.append(sentence)
            return None
        self._said.add(words)
        self._count += len(words)
        self._pass_on(sentence)
        if self._most_words and self._count >= self._most_words and sentence.rstrip().endswith((".", "!", "?", "…")):
            self.offered = "" if sentence.rstrip().endswith("?") else self._offer(sentence)
            if self.offered:
                self._pass_on(self.offered)
            return False
        return None

    def _pass_on(self, sentence: str) -> None:
        assert self._say is not None
        self._say(sentence, self._index)
        self._index += 1

    def tools_have_run(self) -> None:
        """Say "Işıkları kapatıyorum." once the tool that does it was used."""
        held, self._held = self._held, []
        if held and not empty_promise(" ".join(held), self._used, self.asked):
            for sentence in held:
                self._speak(frozenset(), sentence)


__all__ = ["TurnSpeech"]
