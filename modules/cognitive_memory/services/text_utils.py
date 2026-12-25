from __future__ import annotations

import re
from functools import lru_cache
from typing import FrozenSet, List

_TOKEN_RE = re.compile(r"[\wçğıöşüÇĞİÖŞÜ]+", re.UNICODE)
_TR_DEVOICE = str.maketrans({"ğ": "k", "d": "t", "b": "p", "c": "ç"})


def _tokens(text: str) -> List[str]:
    return [t.lower() for t in _TOKEN_RE.findall(str(text or "")) if len(t) > 1]


def _stem_tokens(text: str) -> set[str]:
    words = _tokens(text)
    out = set(words)
    for w in words:
        if len(w) >= 4:
            out.add(f"#{w[:4]}")
        if len(w) >= 5:
            p5 = w[:5]
            out.add(f"#{p5[:-1] + p5[-1].translate(_TR_DEVOICE)}")
    return out


# "anahtarım", "gözlüğü", "kumandası", "kitaplarımı", "mantıdır": plural, owner, case and "is", written without ı, ü, ğ and ş.
_FOLD = str.maketrans("ıüöğşçâîû", "iuogscaiu")
_ENDING_RE = re.compile(
    r"(?:l[ea]r)?(?:[iu]?[mn](?:[iu]z)?|s?[iu])?(?:[yn]?[iuea]|n?[dt][ea]n?|n?[iu]n|y?l[ea])?(?:[dt][iu]r)?"
)
_HARDEN = {"g": "k", "b": "p", "d": "t"}
_SHORTEST_STEM = 3
_SURE_STEM = 5  # two different words rarely share this much


def tr_lower(text: str) -> str:
    """Small letters the Turkish way; ``str.lower`` turns İ into two characters and I into i."""
    return str(text or "").replace("İ", "i").replace("I", "ı").lower()


@lru_cache(maxsize=16384)
def _stems(word: str) -> FrozenSet[str]:
    """The word itself and what remains without a possible ending."""
    stems = {word}
    for end in range(_SHORTEST_STEM, len(word)):
        if _ENDING_RE.fullmatch(word, end):
            stem = word[:end]
            stems |= {stem, stem[:-1] + _HARDEN.get(stem[-1], stem[-1])}
    return frozenset(stems)


def _same_word(one: str, other: str) -> bool:
    ones, others = _stems(one), _stems(other)
    return one in others or other in ones or any(len(stem) >= _SURE_STEM for stem in ones & others)


def _folded(text: str) -> List[str]:
    return [word.translate(_FOLD) for word in _TOKEN_RE.findall(tr_lower(text).replace("_", " "))]


def same_thing(wanted: str, name: str) -> bool:
    """Whether two names mean the same kind of thing: in Turkish the last word says what it is."""
    one, other = _folded(wanted), _folded(name)
    return bool(one and other) and _same_word(one[-1], other[-1])


def shared_words(wanted: str, text: str) -> int:
    """How many words of ``wanted`` occur in ``text``, in any form."""
    words = _folded(text)
    return sum(any(_same_word(word, other) for other in words) for word in _folded(wanted))


__all__ = ["_TOKEN_RE", "_TR_DEVOICE", "_tokens", "_stem_tokens", "same_thing", "shared_words", "tr_lower"]
