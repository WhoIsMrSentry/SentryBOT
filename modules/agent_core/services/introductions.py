"""Who somebody is: "bu Ayşe", "beni hatırla", "ben kimim".

"Bu Ayşe" stands in front of the robot, "kız kardeşimin adı Ayşe" does not; only in the first case the face in the camera
picture may be kept under this name.
"""
from __future__ import annotations

import re
from typing import Sequence

from .tool_picker import fold

_NOBODY = frozenset({
    "", "user", "kullanici", "sen", "ben", "o", "bu", "me", "you", "him", "her", "unknown", "bilinmiyor", "tanimsiz", "owner", "sahip",
    "sahibim", "person", "kisi", "guest", "misafir", "stranger", "yabanci", "friend", "arkadas", "arkadasim", "speaker", "name", "isim",
})
_WHO_THEY_ARE = r"(?:(?!aksam)\w+m|da|de|sana|en|yakin|iyi|kiz|erkek|kucuk|buyuk|is|okul)"  # "bu benim en iyi arkadaşım Ayşe"
_IN_FRONT = r"(?:bu|bak|iste|karsindaki|yanimdaki|onundeki|ben|i am|i'm|this is|here is|here's|meet)"
_WHO_AM_I = re.compile(
    r"\b(?:ben kimim|kimim ben|kim oldugumu|benim adim ne(?:ydi)?|adimi (?:biliyor|hatirliyor|soyle)\w*|beni (?:tani(?:yor|di)|hatirl(?:iyor|adi))\w*"
    r"|who am i|what(?:'s| is) my name|(?:do|did|can) you (?:still )?(?:know|remember|recogni[sz]e) (?:me|my name|who i am))\b"
)
_NO_NAME = re.compile(r"\b(?:evet|hayir|yok|bos ?ver|vazgec\w*|iptal|tamam|dur|sus|neden|niye|ne|yes|no|never ?mind|cancel|why|okay|ok)\b")
_SHORT_INTRODUCTION = re.compile(rf"\b{_IN_FRONT}(?: de)? (?:(?:{_WHO_THEY_ARE}|my|our|the|\w+ friend) ){{0,4}}[\w'’]+(?: \w+)?$")
_THE_NAME_FOLLOWS = r"\b{front}(?: de)? (?:(?:{about}|my|our|the|\w+ friend) ){{0,4}}{name}(?:['’]?y?[iu]m)?(?![\w'’])"
_WANTS_TO_BE_KNOWN = re.compile(
    r"\b(?:beni (?:\w+ ){0,3}(?:hatirla|unutma|tani|kaydet|ogren)|yuzu(?:mu|nu)|adim|ismim|tanis(?:tir\w*|in|alim|sana)?"
    r"|my name|remember me|(?:my|his|her|their) face)\b"
)
_ONLY_A_NAME = re.compile(r"^(?:adim |ismim |my name is |it's |call me )?{name}(?:['’]?y?[iu]m)?$".replace("{name}", r"\w+(?: \w+)?"))


def _plain(sentence: str) -> str:
    return " ".join(re.sub(r"[,.!?;:\"“”]", " ", fold(sentence)).split())


def is_a_name(name: str) -> bool:
    """A small model writes "user" or "ben" when nobody has told it a name."""
    return _plain(name) not in _NOBODY


def was_said(name: str, *sentences: str) -> bool:
    first = (_plain(name).split() or [""])[0]
    return bool(first) and any(re.search(rf"\b{re.escape(first)}", _plain(sentence)) for sentence in sentences)


def wants_to_be_known(sentence: str) -> bool:
    """ "Beni hatırla", "yüzümü kaydet": it is about the one who says it."""
    return bool(_WANTS_TO_BE_KNOWN.search(_plain(sentence)))


def asks_to_be_saved(sentence: str) -> bool:
    """ "Beni hatırla, ben Can" does, "beni hatırlıyor musun" does not."""
    return wants_to_be_known(sentence) and not asks_who_they_are(sentence)


def is_in_front(name: str, sentence: str, before: str = "") -> bool:
    """``before`` is the sentence before this one: after "beni hatırla" the answer to "adın ne?" is only a name."""
    heard, first = _plain(sentence), (_plain(name).split() or [""])[0]
    if not first:
        return False
    follows = _THE_NAME_FOLLOWS.format(front=_IN_FRONT, about=_WHO_THEY_ARE, name=re.escape(first))
    if wants_to_be_known(heard) or re.search(follows, heard):
        return True
    return bool(_ONLY_A_NAME.match(heard)) and wants_to_be_known(before)


def gives_the_name(sentence: str, before: str) -> bool:
    """ "Yüzümü kaydet" - "Adın ne?" - "Can": these one or two words are probably the name."""
    return len(_plain(sentence).split()) <= 2 and not _NO_NAME.search(_plain(sentence)) and wants_to_be_known(_plain(before))


def may_introduce_somebody(sentence: str, before: str = "") -> bool:
    """Whether the tool that saves people could be needed; "bu kalem" sounds the same. ``before``: "yüzümü kaydet", then "Can"."""
    heard = _plain(sentence)
    return gives_the_name(sentence, before) or wants_to_be_known(heard) or bool(_SHORT_INTRODUCTION.search(heard))


def asks_who_they_are(sentence: str) -> bool:
    return bool(_WHO_AM_I.search(_plain(sentence)))


def who_is_asking(speaker: str, in_view: Sequence[str]) -> str:
    """For "ben kimim": what the robot really knows about the one who asks. ``in_view``: names, "Unknown" for a stranger."""
    known = [name for name in (speaker, *(in_view if len(in_view) == 1 else ())) if is_a_name(name)]
    if known:
        return f"[WHO ASKS THIS] They want to know who THEY are, not who you are. You recognise them: this is {known[0]}. Tell them."
    seen = "You see them, but you do not know this face" if in_view else "You do not see them now"
    return (
        f"[WHO ASKS THIS] They want to know who THEY are, not who you are. {seen}, so you do not know it. Say that openly, "
        "never guess a name, and ask for their name."
    )


__all__ = ["asks_to_be_saved", "asks_who_they_are", "gives_the_name", "is_a_name", "is_in_front", "may_introduce_somebody", "wants_to_be_known", "was_said", "who_is_asking"]
