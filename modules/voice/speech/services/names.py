"""Words the recognisers get wrong: both write "century" for "Sentry" and "kitap hesabı" for "GitHub hesabı"."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Tuple

_SHORT = 5  # words; in a longer sentence a name stands at the beginning or the end, or the word is meant as it is
_MEANT_BEFORE = re.compile(
    r"(?:the|this|that|last|next|a|an|each|every|which|what|per|half|quarter|new|bu|bir|hangi|her|geçen"
    r"|\w*\d\w*|\w+(?:st|nd|rd|th)|\w+[ıiuü]nc[ıiuü])",
    re.IGNORECASE,
)
_MEANT_AFTER = re.compile(r"(?:of|ago|later|old|fox)", re.IGNORECASE)


def _any_of(words: Any) -> str:
    return "|".join(re.escape(str(word)) for word in words or [])


def _beside(rule: Mapping[str, Any]) -> Tuple["re.Pattern[str]", str]:
    """An ordinary word that is wrong only before or after certain others, which are given by their beginnings."""
    after, before = _any_of(rule.get("after")), _any_of(rule.get("before"))
    pattern = rf"(?<!\w)(?:{_any_of(rule['written'])})(?!\w)"
    if after:
        pattern = rf"(?<!\w)((?:{after})\w*\s+){pattern}"
    if before:
        pattern += rf"(?=\s+(?:{before}))"
    return re.compile(pattern, re.IGNORECASE), (r"\1" if after else "") + str(rule["meant"])


class Names:
    def __init__(self, misheard: Any, beside: Any = None) -> None:
        """`misheard`: name -> what is written instead of it. `beside`: rules `written`, `meant`, `before`, `after`."""
        self._rules: List[Tuple["re.Pattern[str]", str]] = [
            _beside(rule) for rule in beside or [] if rule.get("before") or rule.get("after")
        ]
        known: Mapping[str, Any] = misheard if isinstance(misheard, dict) else {}
        self._names: Dict[str, str] = {
            str(wrong).lower(): str(name) for name, wrongs in known.items() for wrong in (wrongs or [])
        }
        words = "|".join(re.escape(wrong) for wrong in sorted(self._names, key=len, reverse=True))
        self._pattern = re.compile(rf"(?<!\w)(?:{words})(?!\w)", re.IGNORECASE) if words else None

    def restore(self, text: str) -> str:
        for pattern, meant in self._rules:
            text = pattern.sub(meant, text)
        if self._pattern is None or not text:
            return text
        short = len(text.split()) <= _SHORT

        def name(found: "re.Match[str]") -> str:
            before, after = text[: found.start()].split(), text[found.end() :].split()
            meant_as_it_is = (
                (before and _MEANT_BEFORE.fullmatch(before[-1]))
                or (after and _MEANT_AFTER.fullmatch(after[0]))
                or not (short or not before or not after)
            )
            return found.group() if meant_as_it_is else self._names[found.group().lower()]

        return self._pattern.sub(name, text)


__all__ = ["Names"]
