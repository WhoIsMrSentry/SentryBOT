"""Turkish number words become digits: "otuz beş derece" -> "35 derece".

The local recognizer writes numbers as words, commands are read with digits. `with_digits` touches only numbers with a
unit, because "yüz", "altı", "yedi" and "bir" are ordinary words as well. `all_digits` takes every one of them, for a
sentence that is known to be a command; spoken aloud the digits are the same words again.
"""
from __future__ import annotations

import re

_ONES = {"sıfır": 0, "bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7, "sekiz": 8, "dokuz": 9}
_TENS = {"on": 10, "yirmi": 20, "otuz": 30, "kırk": 40, "elli": 50, "altmış": 60, "yetmiş": 70, "seksen": 80, "doksan": 90}
_UNITS = "derece|dakika|saniye|saat|santim|metre"
_WORD = "|".join([*_ONES, *_TENS, "yüz"])
_NUMBER = re.compile(rf"\b((?:{_WORD})(?: (?:{_WORD}))*)(?= (?:{_UNITS}))")


_ENDING = r"(?:(?:y|n)?[aeıiuü]|[dt][ae]n?)"
_BEFORE_ENDING = "|".join(word for word in (*_ONES, *_TENS) if word not in ("on", "bir", "altı"))  # "ona", "biri", "altında"
_ANY_NUMBER = re.compile(
    rf"\b((?:(?:{_WORD}) )*)(?:({_WORD})|({_BEFORE_ENDING})({_ENDING}))\b", re.IGNORECASE
)


def _value(words: str) -> str:
    total = 0
    for word in words.split():
        total = max(1, total) * 100 if word == "yüz" else total + _ONES.get(word, 0) + _TENS.get(word, 0)
    return str(total)


def all_digits(text: str) -> str:
    """"saat sekizde" -> "saat 8'de"."""
    def digits(match: "re.Match[str]") -> str:
        number = _value((match.group(1) + (match.group(2) or match.group(3))).lower())
        return f"{number}'{match.group(4)}" if match.group(4) else number

    return _ANY_NUMBER.sub(digits, re.sub(r"\b([Ss]aat|yarın|sabah|akşam) onda\b", r"\1 10'da", text))


def with_digits(text: str) -> str:
    return _NUMBER.sub(lambda match: _value(match.group(1)), text)
