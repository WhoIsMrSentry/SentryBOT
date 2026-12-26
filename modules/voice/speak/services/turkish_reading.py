"""Written Turkish -> what the EMA voice can read: small letters, no digits, short forms written out.

Numbers, dates, clock times and units go through `normalizer-tr`. Where that package is missing (it has no
ready-made file for the Pi) or leaves something as it is, `numbers_as_words` below reads the digits.
The acronym rules follow turkish-neural-tts (Apache-2.0), see config/turkish_reading.yml for the lists.
"""
from __future__ import annotations

from functools import lru_cache
import logging
from pathlib import Path
import re
from typing import Any, Callable, Dict
import unicodedata

import yaml

logger = logging.getLogger("speak.turkish_reading")

LISTS = Path(__file__).resolve().parents[1] / "config" / "turkish_reading.yml"
SYMBOLS = " !\"%&'(),-./:;?abcdefghijklmnopqrstuvwxyzçöüğış"  # what the voice knows, in the order of its ids
_ONES = ("", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz")
_TENS = ("", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan")
_THOUSANDS = ("", "bin", "milyon", "milyar", "trilyon")
_MONTHS = ("ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim", "kasım", "aralık")
_ORDINAL_VOWEL = {"a": "ı", "ı": "ı", "e": "i", "i": "i", "o": "u", "u": "u", "ö": "ü", "ü": "ü"}
_LIKE = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "´": "'", "`": "'", "“": '"', "”": '"', "„": '"', "«": '"',
                       "»": '"', "–": "-", "—": "-", "−": "-", "…": "...", "İ": "i", "I": "ı"})
_WORD = re.compile(r"(?<![\d%] )(?<![\w])[^\W\d_]+(?:['’][^\W\d_]+)?")  # not a unit after a number: "15 GB"
_LONE_LETTER = re.compile(r"\b[bcçdfgğhjklmnpqrsştvwxyz]\b")
_LETTER_BY_DIGIT = re.compile(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])")
_CLOCK = re.compile(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\b(?![.,]?\d)")
_DATE = re.compile(r"\b(\d{1,2})[./](0?[1-9]|1[0-2])[./](\d{4})\b")
_ORDINAL = re.compile(r"(?<![\d.,])(\d{1,3})\.(?= [a-zçğıöşü])")
_UNIT = re.compile(r"(?<=\d)\s?([^\W\d_]{1,4})\b")
_NUMBER = re.compile(r"(%\s*)?(?:(?<![\w.,])(-))?(\d{1,3}(?:\.\d{3})+(?![.\d])|\d+)(?:,(\d+))?")


@lru_cache(maxsize=1)
def _lists() -> Dict[str, Any]:
    lists = yaml.safe_load(LISTS.read_text(encoding="utf-8")) or {}
    return {**lists, "turkish_acronyms": frozenset(lists["turkish_acronyms"]),
            "english_acronyms": frozenset(lists["english_acronyms"])}


def whole_number(digits: str) -> str:
    """"1250" -> "bin iki yüz elli"; a number too long to have a name is read digit by digit."""
    if len(digits) > 3 * len(_THOUSANDS) or (len(digits) > 1 and digits[0] == "0"):
        return " ".join(_ONES[int(d)] or "sıfır" for d in digits)
    words = []
    for power in range((len(digits) - 1) // 3, -1, -1):
        group = int(digits[: len(digits) - 3 * power][-3:])
        hundreds, rest = divmod(group, 100)
        if hundreds:
            words += [_ONES[hundreds] if hundreds > 1 else "", "yüz"]
        if not (power == 1 and group == 1):  # "bin", not "bir bin"
            words += [_TENS[rest // 10], _ONES[rest % 10]]
        if group:
            words.append(_THOUSANDS[power])
    return " ".join(filter(None, words)) or "sıfır"


def _number(match: "re.Match[str]") -> str:
    percent, minus, whole, part = match.groups()
    said = [("yüzde " if percent else "") + ("eksi " if minus else "") + whole_number(whole.replace(".", ""))]
    if part:
        said.append(f" virgül {whole_number(part)}")
    return "".join(said)


def _clock(match: "re.Match[str]") -> str:
    hour, minute = str(int(match.group(1))), match.group(2)
    minutes = "" if minute == "00" else f"sıfır {whole_number(minute[1])}" if minute[0] == "0" else whole_number(minute)
    return f"{whole_number(hour)} {minutes}".strip()


def _ordinal(match: "re.Match[str]") -> str:
    """"3." -> "üçüncü"."""
    word = whole_number(match.group(1))
    vowel = _ORDINAL_VOWEL[[c for c in word if c in _ORDINAL_VOWEL][-1]]
    stem = word[:-1] + "d" if word.endswith("dört") else word
    return stem + ("" if stem[-1] in _ORDINAL_VOWEL else vowel) + "nc" + vowel


def numbers_as_words(text: str) -> str:
    text = _DATE.sub(lambda m: f"{int(m.group(1))} {_MONTHS[int(m.group(2)) - 1]} {m.group(3)}", text)
    text = _UNIT.sub(lambda m: f" {_lists()['units'].get(m.group(1), m.group(1))}", _ORDINAL.sub(_ordinal, text))
    return _NUMBER.sub(_number, _LETTER_BY_DIGIT.sub(" ", _CLOCK.sub(_clock, text)))


@lru_cache(maxsize=1)
def _normalizer() -> Callable[[str], str]:
    try:
        from normalizer_tr import Normalizer

        normalizer = Normalizer()
    except Exception as exc:
        logger.warning("normalizer-tr is not installed (%s); dates and units are read more simply", exc)
        return lambda text: text
    return lambda text: normalizer.normalize(text).normalized_text  # what it is unsure of it leaves


def _normalized(text: str) -> str:
    try:
        return _normalizer()(text)
    except Exception as exc:
        logger.debug("normalizer-tr refused a sentence: %s", exc)
        return text


def _letters(word: str) -> str:
    lists = _lists()
    turkish = word in lists["turkish_acronyms"] or any(c in "ÇĞİÖŞÜ" for c in word)
    names = lists["turkish_letters" if turkish else "english_letters"]
    return " ".join(names.get(c.translate(_LIKE).lower(), names.get(c.lower(), "")) for c in word)


def _spelled(word: str) -> bool:
    lists = _lists()
    if word in lists["turkish_acronyms"] or word in lists["english_acronyms"]:
        return True
    return 2 <= len(word) <= 6 and word.isupper() and not any(c in "AEIİOÖUÜ" for c in word)


def _word(match: "re.Match[str]") -> str:
    base, _, suffix = match.group().replace("’", "'").partition("'")
    return (_letters(base) if _spelled(base) else base) + suffix


def _without_pictures(text: str) -> str:
    """No emoji and the like: the normalizer would read out their code numbers."""
    kinds = ((char, unicodedata.category(char)) for char in unicodedata.normalize("NFC", text))
    return "".join(char if kind[0] in "LNPZ" or kind in {"Sc", "Sm", "Sk"} else " " for char, kind in kinds)


def _known_letters(text: str) -> str:
    out = []
    for char in text.translate(_LIKE).lower():
        plain = "".join(c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c))
        out.append(char if char in SYMBOLS else plain if plain and all(c in SYMBOLS for c in plain) else " ")
    return "".join(out)


def readable(text: str) -> str:
    """`text` as the voice has to get it. Empty when nothing in it can be said."""
    for sign, said in _lists()["words"].items():
        text = text.replace(sign, said)
    text = _known_letters(numbers_as_words(_normalized(_WORD.sub(_word, _without_pictures(text)))))
    text = _LONE_LETTER.sub(lambda m: _lists()["turkish_letters"][m.group()], text)
    text = re.sub(r"(?<=[^\W\d_])\.(?=[^\W\d_])", " nokta ", " ".join(text.split()))
    text = re.sub(r"(?<=[^\W\d_])'(?=[^\W\d_])", "", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text if any(c.isalpha() for c in text) else ""
