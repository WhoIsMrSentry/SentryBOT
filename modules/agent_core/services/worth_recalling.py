"""What is worth reading again when the robot searches its memory for something.

It once told its owner "I know nothing about you" because it had said so before: its own old "I don't know" was the
line most like the question, and the answer it had found that morning did not make the list.
"""
from __future__ import annotations

import re
from typing import List

from modules.cognitive_memory.services.text_utils import _TOKEN_RE, tr_lower

_KNOWS_NOTHING = re.compile(
    r"bulamad[ıi]|bulunamad[ıi]|bulunm[ua]yor|bilgi(?:m|si)? yok|bilmiyorum|hat[ıi]rlam[ıi]yorum|sonu[çc] alamad"
    r"|d[öo]nd[üu]rmedi|[çc]al[ıi][şs]m[ıi]yor|ba[şs]ar[ıi]s[ıi]z oldu"
    r"|don'?t (?:have|know|remember)|do not (?:have|know)|could(?:n'?t| not) find|did(?:n'?t| not) find|no (?:information|results)",
    re.IGNORECASE,
)
_SPEAKS_OF_MEMORY = re.compile(r"\W*(?:haf[ıi]za|belle[ğg]im|(?:in )?my memor)", re.IGNORECASE)
_WHO_ARE_YOU = re.compile(r"kendini tan[ıi]t|introduce yourself", re.IGNORECASE)  # the persona knows that anyway
_FIRST_SENTENCE = re.compile(r"[^.!?\n]*")

# Words of a question that say nothing about its subject, and words for the memory itself.
_ASKING = frozenset(
    "hakkında hakkındaki ne neler nedir kim kimdir nerede nereye nasıl hangi kaç var mı mi mu mü biliyor biliyorsun "
    "musun misin hatırlıyor hatırlıyorsun hatırla söyle anlat bak bana ilgili olan ve ile bir bu "
    "what who where which when how is are do does did you know remember tell me about anything the of my".split()
)
_MEMORY = re.compile(r"haf[ıi]za|belle[ğgk]|veri$|veritaban|taban[ıi]na|kay[ıi]t|kaydet|her|[şs]ey|t[üu]m|hepsi|memor|everything|all$|database")


def subject_words(query: str) -> List[str]:
    """What the question is about; nothing for "what do you have in your memory"."""
    words = _TOKEN_RE.findall(tr_lower(query))
    return [word for word in words if word not in _ASKING and not _MEMORY.match(word)]


def says_something(dialogue: str) -> bool:
    """False for "User: ... | Bot: ..." when the robot knew nothing, said nothing, or spoke of itself or its memory."""
    said, separator, reply = str(dialogue or "").partition("| Bot:")
    if not separator:
        return bool(said.strip())
    if _WHO_ARE_YOU.search(said):
        return False
    begin = _FIRST_SENTENCE.match(reply.strip()).group()  # type: ignore[union-attr]
    return bool(begin.strip()) and not _SPEAKS_OF_MEMORY.match(begin) and not _KNOWS_NOTHING.search(begin)


def question_of(dialogue: str) -> str:
    """The same question asked ten times is one memory."""
    return tr_lower(str(dialogue or "").partition("| Bot:")[0]).strip()


__all__ = ["question_of", "says_something", "subject_words"]
