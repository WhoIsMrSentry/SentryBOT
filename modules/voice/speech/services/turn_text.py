"""Do these words sound finished? The answer decides how long a silence may last before the robot replies."""
from __future__ import annotations

import re

URGENT, COMPLETE, UNFINISHED = "urgent", "complete", "unfinished"

# Words that lead on to something. Words that also end sentences ("bu", "da", "benim", "on") are left out:
# a wrong entry costs every such sentence almost a second.
_LEADS_ON = {
    "tr": frozenset(
        "ve veya yahut ama fakat ancak lakin çünkü yani eğer hem ya bir için ile diye gibi şey mesela sanki "
        "hatta ayrıca ee eee ıı ııı ımm hmm hımm şöyle".split()
    ),
    "en": frozenset(
        "and or but because the a an to of my your if when while with than so um umm uh uhm hmm like".split()
    ),
}
# gidip, giderken, gelince, yaparak, baktıkça, olursa, geldiğinde
_LEADS_ON_ENDING = re.compile(
    r"\w{2,}(?:[ıiuü]p|[aeıiuü]rken|yorken|[ae]cekken|m[ıiuü]şken|[ae]r[ae]k|[dt][ıiuü]k[çc][ae]"
    r"|(?:[ıiuü]r|[ae]r|yor|m[ıiuü]ş|[ae]c[ae][kğ]|m[ae]z)s[ae](?:m|n|k|n[ıi]z|l[ae]r)?|[dt][ıiuü]ğ\w*d[ae])$"
)
_LEADS_ON_NCE = re.compile(r"\w+(?:[lrnştkpyd])[ıiuü]nc[ae]$")
_COMPLETE_WORDS = frozenset(
    "grup kulüp kayıp garip sahip takip galip nasip talip edip gerek merak bayrak erkek düşünce ikinci yeterince "
    "arsa kursa bursa".split()
)


def is_urgent(text: str) -> bool:
    """An emergency stop such as "dur" or "stop"."""
    from modules.agent_core.services.system1_rules import classify

    decision = classify(text)
    return decision is not None and decision.target_module == "emergency_stop"


def _leads_on(word: str, language: str) -> bool:
    if language == "en":
        return word in _LEADS_ON["en"]
    if word in _COMPLETE_WORDS:
        return False
    return word in _LEADS_ON["tr"] or bool(_LEADS_ON_ENDING.match(word) or _LEADS_ON_NCE.match(word))


def sentence_state(text: str, language: str = "tr") -> str:
    """`urgent` ("dur"), `complete`, or `unfinished` ("yarın hava güzel olursa ve")."""
    if not str(text or "").strip():
        return COMPLETE
    if is_urgent(text):
        return URGENT
    words = re.findall(r"[^\W\d_]+", text.replace("İ", "i").replace("I", "ı" if language != "en" else "i").lower())
    lang = str(language or "tr").split("-", 1)[0].lower()
    return UNFINISHED if words and _leads_on(words[-1], lang) else COMPLETE
