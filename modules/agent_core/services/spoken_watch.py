"""Reads "Ayşe gelince haber ver" and "biri gelince ışığı yak" without a language model: what to watch for, and what then."""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from .spoken_time import read as read_time
from .tool_picker import fold

_TELL = r"(?:haber ver\w*|haberim olsun|haberdar et\w*|soyle\w*|uyar\w*|bildir\w*|seslen\w*)"
_EVENTS = (
    ("comes", r"(?:gelirse|gelince|geldiginde|geldigi (?:zaman|an)|gelir gelmez|girerse|girince|girdiginde)"),
    ("leaves", r"(?:giderse|gidince|gittiginde|gittigi (?:zaman|an)|ayrilirsa|ayrilinca|cikarsa|cikinca|ciktiginda)"),
    ("thing_seen", r"(?:gorursen|gorunce|gordugunde|gordugun (?:zaman|an))"),
)
_EN_EVENTS = (
    ("comes", r"(?:comes?|arrives?|shows? up|enters?|is here|gets? here|walks? in)"),
    ("leaves", r"(?:leaves?|goes away|has left|is gone)"),
)
_PLACE = r"(?:(?:buraya|eve|odaya|odadan|evden|iceri|iceriye|kapiya|yanima|yanina|geri|tekrar|back|home|in) )*"
_START = r"(?:(?:eger|lutfen|bana|robot|hey|tamam|simdi|peki|please|robot) )*"
_FILLING = re.compile(r"\b(?:bana|hemen|lutfen|beni|bize|sen|de|mutlaka|olur mu|tamam mi|misin|please)\b")
_QUOTE = re.compile(r"(?P<say>.+?)(?: (?:diye )?(?:de|soyle|seslen))$")
_BATTERY = re.compile(
    r"\b(?:pil|sarj|batarya)\w*\b(?:.*?\b(?:yuzde ?|%)?(?P<percent>\d{1,2})\b)?.*\b(?:azal|dus|bit|altina)\w*(?: \w+(?:se|sa|nce|nca))?(?P<rest> .+)$"
    r"|\b(?:tell|warn|alert|let) me\b.*\bbattery\b.*?\b(?:low|falls?|drops?|below|empty)\b(?:.*?(?P<number>\d{1,2}))?"
)
_AND = re.compile(r" (?:ve|sonra|and|then) ")
_TELLS = re.compile(rf"\b{_TELL}|\bde$")
_EVERY = re.compile(r"\b(?:her(?: seferinde| zaman)?|every time|whenever)\b ?")
_ANYONE = re.compile(r"\b(?:bir(?:i|isi|ileri)(?:ni)?|kimse(?:yi)?|herhangi|herkes|insan|someone|somebody|anyone|anybody)\b")
_STRANGER = re.compile(r"\b(?:yabanci\w*|tanimadig\w+|stranger)\b")
_NOBODY = re.compile(rf"^{_PLACE}$")

_TR = tuple((event, re.compile(rf"^{_START}(?P<who>.+?) {_PLACE}{when}\b ?(?P<rest>.+?)(?: m[iu]s[iu]n)?$")) for event, when in _EVENTS)
_TR_TOLD_FIRST = tuple((event, re.compile(rf"^{_START}{_TELL} (?P<who>.+?) {_PLACE}{when}(?P<rest>)$")) for event, when in _EVENTS)
_EN = tuple(
    (event, re.compile(
        rf"^{_START}(?:can you |could you )?(?:tell|let|warn|alert) me (?:know )?(?:when|if|once|as soon as|every time|whenever) "
        rf"(?P<who>.+?) {_PLACE}{when}(?: in| home| back| over| here)?(?P<rest>)$"
    ))
    for event, when in _EN_EVENTS
) + tuple(
    (event, re.compile(rf"^{_START}(?:when|if|once|as soon as|every time|whenever) (?P<who>.+?) {_PLACE}{when}(?: in| home| back| over| here)? (?P<rest>.+)$"))
    for event, when in _EN_EVENTS
)
IsOrder = Callable[[str], bool]


def read(sentence: str, is_order: IsOrder = lambda _words: False) -> Optional[Dict[str, Any]]:
    """The arguments of the tool ``tell_when``; None when the sentence is not understood for sure.

    ``is_order`` knows what the robot can do by itself later: "ışığı yak"."""
    words = " ".join(str(sentence or "").split()).strip(" .!?")
    text = fold(words).replace(",", " ")
    battery = _BATTERY.search(text)
    if battery:
        percent = battery["percent"] or battery["number"]
        then = _what_then(battery, words, is_order)
        return None if then is None else {"event": "battery_low", **({"percent": float(percent)} if percent else {}), **then}
    until = read_time(words) if "kadar" in text or "until" in text else None
    for event, pattern in (*_TR, *_TR_TOLD_FIRST, *_EN):
        match = pattern.match(text)
        if match is None:
            continue
        then = _what_then(match, words, is_order)
        who = _who(event, words[match.start("who"):match.end("who")])
        if then is None or who is None:
            return None
        return {
            **who, **then, **({"every_time": True} if _EVERY.search(text) else {}),
            **({"until": until.arguments["at"]} if until and until.arguments.get("at") else {}),
        }
    return None


def _what_then(match: "re.Match[str]", words: str, is_order: IsOrder) -> Optional[Dict[str, Any]]:
    """``do``: "ışığı yak ve dans et". ``say``: the words for it. ``tell``: to do both. None: only the model understands it."""
    begin, end = match.span("rest")
    if begin == end:  # "tell me when somebody comes"
        return {}
    orders, begin, end = _orders(words, begin, end, is_order)
    if begin >= end:
        return {"do": orders}
    say = _to_say(fold(words[begin:end]).replace(",", " "), words[begin:end])
    if say is None:
        return None
    return {**({"do": orders, "tell": True} if orders else {}), **({"say": say} if say else {})}


def _orders(words: str, begin: int, end: int, is_order: IsOrder) -> Tuple[str, int, int]:
    """Takes the orders off both ends; what is left between them is to be said, and may well have an "and" in it."""
    first: List[str] = []
    last: List[str] = []
    while begin < end:
        rest = fold(words[begin:end])
        cuts = [(0, 0), *(cut.span() for cut in _AND.finditer(rest)), (len(rest), len(rest))]
        if is_order(_plain(words[begin:begin + cuts[1][0]])):
            first.append(_plain(words[begin:begin + cuts[1][0]]))
            begin += cuts[1][1]
        elif is_order(_plain(words[begin + cuts[-2][1]:end])):
            last.insert(0, _plain(words[begin + cuts[-2][1]:end]))
            end = begin + cuts[-2][0]
        else:
            break
    return " ve ".join(first + last), begin, end


def _plain(words: str) -> str:
    """Without "lütfen" and "bana", which belong to nobody once the time has come."""
    return " ".join(word for word in words.strip(" ,").split() if not _FILLING.fullmatch(fold(word).strip(",")))


def _to_say(rest: str, words: str) -> Optional[str]:
    """Empty: the robot says what happened. None: something is to be said that only the model can put into words."""
    if not _TELLS.search(rest):
        return None
    if not _FILLING.sub("", re.sub(_TELL, "", rest)).strip() or "kadar" in rest:
        return ""
    quote = _QUOTE.match(rest)
    if quote is None or "diye" not in rest and not rest.endswith(" de"):
        return None
    said = words[:quote.end("say")].strip(" ,")
    return re.sub(r"^(?:ona|onlara|bana)\s+|\s+diye$", "", said, flags=re.IGNORECASE)


def _who(event: str, name: str) -> Optional[Dict[str, Any]]:
    """The event and whom it is about. A person who is seen has come."""
    folded = _EVERY.sub("", fold(name)).strip()
    if _STRANGER.search(folded):
        return {"event": "comes" if event == "thing_seen" else event, "who": "stranger"}
    if _ANYONE.search(folded):
        return {"event": "comes" if event == "thing_seen" else event, "who": "anyone"}
    if not folded or _NOBODY.match(f"{folded} ") or len(folded.split()) > 3:
        return None
    person = re.sub(r"['’]\w+$", "", re.sub(r"\b[Hh]er\b ?", "", name)).strip()
    return {"event": "comes" if event == "thing_seen" and person != name.strip() else event, "who": person}


__all__ = ["read"]
