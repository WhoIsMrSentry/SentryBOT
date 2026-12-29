"""Is the sentence about what the camera shows? "Elimdeki ne", "sağımda ne var", "bu ne renk", "şu an ne görüyorsun".

Then the robot looks before the language model is asked: left to itself the model often answered without looking.
Sentences are compared in small letters without the Turkish dots, see ``fold``. What the patterns do not know may still
be recognised by its meaning (``system1_examples.py``).
"""
from __future__ import annotations

import re

from .tool_picker import fold

# A place somebody points at: around the person, around the robot, or in the room.
_BODY = r"(?:sag|sol|on|ark|arka|karsi|yan|ust|uzer|alt|el|kucag|omz|boyn|bas|kafa|yuz|cevre|etraf)"
_NEAR = rf"{_BODY}[iu]?(?:m|n|m[iu]z|n[iu]z|lar[iu]m)(?:[iu]?n)?d[ae]"
_ASIDE = r"(?:sag|sol|on|arka|karsi|yan|ust|alt)\s+(?:taraf|yan|kose)(?:[iu]?(?:m|n|m[iu]z))?(?:[iu]?n)?d[ae]"
_ROOM = (
    r"(?:oda|masa|sehpa|raf|duvar|yer|dolab|dolap|koltuk|kanepe|yatak|tezgah|kose|bura|sura|ora|etraf|cevre|kamera|goruntu|"
    r"ekran|resim|kadraj|arka plan|karsi|on|arka|yan|ust|sag|sol)(?:[iu]?(?:m|m[iu]z))?(?:[iu]?n)?[dt][ae]"
)
_PLACE = rf"\b(?:{_NEAR}|{_ASIDE}|{_ROOM}|(?:ust|on|yan|alt|arka)[iu]nde)(?:ki(?:ler)?)?\b"
_IS = r"(?:var|goruyor\w*|gorun\w+|gorebil\w+|duruyor|asili|yaziyor|renk\w*|tutuyorum)"
_WHAT = (
    rf"(?:\b(?:ne(?:ler)?|kim(?:ler)?|kac\s+\w+|hangi\s+\w+)\s+(?:\w+\s+)?{_IS}\b|\b(?:ne|neler|nedir|neydi|kim)\W*$|"
    r"\b(?:biri(?:leri)?|kimse|bir\s?sey|\w+)\s+var\s+mi\b|\bvar\s+mi\b)"
)
_MINE = r"(?:tisort|gomle[kg]|kazag?|ceket|elbise|pantolon|sac|goz|gozlug?|sapka|kiyafet|ayakkabi|kolye|saat)\w*[iu]?m(?:[iu]n)?"
_FIXED = r"(?:duvar|masa|perde|koltuk|sandalye|hali|kapi|lamba|pencere|dolab|raf|yatak|yastik|kutu|bardak|fincan|canta)\w*"

_PATTERNS = tuple(re.compile(pattern) for pattern in (
    rf"{_PLACE}[^.?!]{{0,40}}{_WHAT}",
    rf"{_PLACE}[^.?!]{{0,30}}\b(?:(?:asili|bos|dolu|duruyor)\s+m[iu]|nasil|ne\s+olabilir)\b",
    r"\b(?:oda|masa|raf|duvar|yer|cevre|etraf|elim|ustum|arkam)\w*(?:ki|n)?leri\s+(?:say|anlat|sirala)\w*\b|\belim\s+(?:bos|dolu)\s+mu\b",
    rf"^\W*(?:peki|ya|e|ee|pekala)\W+(?:ya\s+)?{_PLACE}\W*$",
    # something is shown
    r"^\W*(?:peki\s+|ya\s+|robot\s+|sentry\s+)?(?:bu|su|bunlar|sunlar|o)(?:nun|nlarin)?(?:\s+\w+){0,2}\s+(?:ne(?:dir|ler)?|neydi|ne\s+renk|kac\s+tane)\W*$",
    r"\b(?:bu|su|o)nu(?:n\s+ne\s+oldugunu)?\s+(?:gor\w+\s+mu|tani\w+\s+mi|biliyor\s+musun|soyle\w*)\b",
    r"\bbu\s+(?:kim|hangi\s+\w+)\W*$",
    r"\bne\s+(?:tutuyor|gosteriyor|giyiyor|giymis|giydim|takiyor)\w*\b|\bkac\s+parma\w+\b|\bnasil\s+gorunuyor\w*\b",
    rf"\b{_FIXED}\s+(?:ne\s+renk|rengi\s+ne)\b",
    rf"\b{_MINE}\s+(?:ne\s+renk|nasil|guzel\s+mi|yakis\w+\s+mi|var\s+mi)\b",
    r"^\W*(?:bu|su)\s+\w+\s+m[iu]\s+(?:yoksa\s+)?\w+\s+m[iu]\b|\bbeni\s+(?:tarif\s+et|anlat)\w*\b",
    # seeing itself
    r"\b(?:ne(?:ler)?|kim(?:i|leri)?|hangi\s+\w+|kac\s+\w+)\s+(?:\w+\s+)?(?:goruyorsun|goruyor|gorebiliyorsun|bakiyorsun|goruluyor)\b",
    r"\b(?:gor(?:uyor|ebiliyor|unuyor)|gorebilir)\s*(?:mu|mi)(?:sun|yum)?\b",
    r"\betraf(?:a|ina)\s+bak\w*\b|\betraf(?:i|ini)\s+(?:tarif|anlat)\w*\b|\bbak\s+bakalim\b.*\bne\b|\b(?:nesne|esya|yuz)(?:ler)?\w*\s+(?:var|say|tani|goster)\w*\b",
    r"\bkamera(?:daki|da|ya)?\s+(?:kisi|kim|ne)\b|\bkamera\s+(?:goruntusu|bakis)\b",
    r"\b(?:bu|su|karsindaki|oradaki)\s+(?:kisi\s+)?kim\b|\bkisi\s+kim\b|\b(?:burada|odada)\s+(?:kim\w*\s+var|kac\s+kisi)\b",
    # English
    r"\bwhat(?:'s|\s+is|\s+are|\s+do|\s+can)?\s+(?:you\s+)?(?:see|on\s+(?:the\s+)?(?:screen|camera|table|wall|floor|desk))\b",
    r"\bwhat\s+(?:am\s+i\s+(?:holding|wearing|showing)|is\s+(?:this|that|in\s+my\s+hand)|colou?r\s+is\s+(?:this|that|my))\b",
    r"\bwhat(?:'s|\s+is)\s+(?:this|that|in\s+my\s+hand|(?:behind|around|next\s+to|in\s+front\s+of|beside)\s+(?:me|you)|on\s+my\s+\w+)\b",
    r"\bis\s+there\s+(?:any|some)(?:thing|one|body)\b.*\b(?:me|you|room|table|wall|floor)\b",
    r"\bwho\s+is\s+(?:that|this|on\s+(?:the\s+)?camera)\b|\b(?:can|do)\s+you\s+see\b|\bdescribe\s+(?:the\s+room|me|what\s+you\s+see)\b|\bhow\s+do\s+i\s+look\b|\blook\s+around\b",
))
# The robot's own display, and words that only look like a question about a thing.
_NOT = re.compile(
    r"\bekran[iu]n(?:da|daki|iz)\w*\b|\b(?:oled|lcd|senin\s+ekran)\w*\b|\bne\s+(?:demek|zaman|bicim|kadar|icin|yap\w*|dusun\w*|diyor\w*)\b|"
    r"\btelevizyonda\b|\bsupposed\s+to\s+mean\b|\bhava\b|\bhaber\w*\b|\btakvim\w*\b|\bgundem\w*\b"
)


def asks_about_the_picture(text: str) -> bool:
    """The words can only be answered by looking; whatever else the sentence asks for."""
    words = fold(str(text or "")).strip()
    return not _NOT.search(words) and any(pattern.search(words) for pattern in _PATTERNS)


__all__ = ["asks_about_the_picture"]
