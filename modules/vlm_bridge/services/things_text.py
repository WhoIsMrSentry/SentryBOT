"""The list of the camera model in words the chat model answers from.

A person in the picture faces the camera, so their right is the left side of the picture. Of "what is on my right?" only
that side is told: from the whole list the chat model took things of the other side as well (measured 2026-12-29).
"""
from __future__ import annotations

import re
from typing import Any, Dict, Sequence, Tuple

from modules.cognitive_memory.services.text_utils import tr_lower

from .people_list import UNKNOWN
from .scene_text import who

_MINE = {"left": "Solunda", "middle": "Karşında", "right": "Sağında"}
_THEIRS = {
    "left": "Soran kişinin sağında", "middle": "Soran kişinin yanında ya da arkasında", "right": "Soran kişinin solunda",
}
_OTHER = {"left": "right", "right": "left"}
# "sağımda", "sol tarafında", "sağınızdaki"; "masanın sağında" is a place at the table, not at one of the two.
_TURKISH_SIDE = re.compile(r"(\w*)\s*\b(sa[ğg]|sol)(?:\s+(?:taraf|yan))?[ıiu]?([mn])(?:[ıiu]z)?(?:[ıiu]?n)?d[ae]")
_ENGLISH_SIDE = re.compile(r"\b(my|your)\s+(left|right)\b")
_BEHIND_ME = re.compile(r"\b(?:arkam|arkam[ıi]z|arka\s+taraf[ıi]m|etraf[ıi]m|çevrem)(?:[ıi]?n)?d[ae]|\b(?:behind|around)\s+me\b")
_BEHIND_YOU = re.compile(r"\b(?:arkan|arka\s+taraf[ıi]n)d[ae]|\bbehind\s+you\b")
_SHOWN = re.compile(
    r"^\W*(?:peki\s+|bak\s+)?(?:bu|şu)(?:nun|nu)?\b(?!\s+an)(?!.*\bvar\b)|\bel(?:im|ler[ıi]m)(?:de|deki)\b|\b(?:göster|tut)\w*(?:di[ğg]|tu[ğg]u|uyor)\w*m\b|"
    r"\bwhat(?:'s|\s+is)\s+this\b|\bin\s+my\s+hand\b|\bam\s+i\s+holding\b"
)


def asked_side(question: str, somebody_there: bool) -> Tuple[str, str]:
    """The side of the picture a question is about and how it is called; ("", "") when it is about no side."""
    words = tr_lower(question)
    english, turkish = _ENGLISH_SIDE.search(words), _TURKISH_SIDE.search(words)
    if english:
        theirs, side = english[1] == "my", english[2]
    elif turkish and (turkish[1] in ("senin", "sizin", "benim") or not re.search(r"[ıiuü]n$", turkish[1])):
        theirs, side = turkish[3] == "m", "left" if turkish[2] == "sol" else "right"
    else:
        return "", ""
    if not theirs:
        return side, _MINE[side]
    return (_OTHER[side], _THEIRS[_OTHER[side]]) if somebody_there else ("", "")  # who is not seen has no side here


def things_text(seen: Dict[str, Any], people: Sequence[Dict[str, Any]], question: str = "") -> str:
    """Everything in the list, or only the place or the shown thing the question is about."""
    words = tr_lower(question)
    if _BEHIND_YOU.search(words):
        return "Kameran yalnız önünü görüyor, arkan görünmüyor."
    somebody_there = bool(people or seen["person"])
    side, called = asked_side(question, somebody_there)
    if side:
        return _at(called, seen, side) or f"{called} bir eşya seçilemiyor."
    if seen["held"] and _SHOWN.search(words):
        return f"Soran kişi sana şunu gösteriyor: {seen['held']}.{_more(seen)}"
    if somebody_there and seen["things"] and _BEHIND_ME.search(words):
        return f"Soran kişinin arkasında ve çevresinde: {_told(seen['things'])}."
    parts = [_who_asks(people) or ("Kamerada biri var ama yüzü görünmüyor, adı yüzünden belli olmuyor." if seen["person"] else "")]
    if somebody_there:
        parts.append(f"Soran kişinin elinde: {seen['held']}." if seen["held"] else "Soran kişinin elinde bir şey görünmüyor.")
        parts.append(f"Üstü başı ve hali: {seen['person']}." if seen["person"] else "")
    elif seen["held"]:
        parts.append(f"Kameraya gösterilen: {seen['held']}.")
    parts += [_at(where, seen, one) for one, where in (_THEIRS if somebody_there else _MINE).items()]
    parts.append("" if seen["things"] else "Başka eşya seçilemiyor.")
    return " ".join(filter(None, parts)) + _more(seen)


def _more(seen: Dict[str, Any]) -> str:
    return f" Ayrıca: {seen['detail']}." if seen["detail"] else ""


def _at(called: str, seen: Dict[str, Any], side: str) -> str:
    there = [thing for thing in seen["things"] if (thing["side"] if thing["side"] in _MINE else "middle") == side]
    return f"{called}: {_told(there)}." if there else ""


def _told(things: Sequence[Dict[str, str]]) -> str:
    return ", ".join(f"{thing['name']} ({thing['where']})" if thing["where"] else thing["name"] for thing in things)


def _who_asks(people: Sequence[Dict[str, Any]]) -> str:
    """Without it "who is on the camera?" was answered with "you and Emir" for Emir alone."""
    if len(people) != 1:
        return f"Kamerada {len(people)} kişi var: {', '.join(who(person) for person in people)}." if people else ""
    if str(people[0].get("name") or UNKNOWN) == UNKNOWN:
        return "Kamerada tek kişi var, o da soran kişi; adını bilmiyorsun."
    return f"Kamerada tek kişi var, o da soran kişi: {who(people[0])}."


__all__ = ["asked_side", "things_text"]
