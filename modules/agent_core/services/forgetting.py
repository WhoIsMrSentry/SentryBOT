"""Forgets what somebody asked the robot to forget, in every place where it is kept.

One sentence lives on as a note, as lines of old talks, as a liking of a person and in the queue of things still to be
learned. Deleting only the note would let the robot know it again tomorrow.
"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable, List, Mapping, Protocol, Sequence, Tuple

from modules.agent_core.services.worth_recalling import subject_words
from modules.cognitive_memory.services.text_utils import _folded, shared_words
from modules.common.failure_log import note_failure

logger = logging.getLogger("agent.forgetting")

FORGET_TOOL = "forget_fact"
_MOST_LISTED = 8
DONE = "Forgotten"  # begins the answer of the tool when something was deleted

_EMPTY_WORDS = frozenset(
    "unut unutur unutabilir unutma sil siler silebilir bunu sunu onu bu su o dedigim dedigimi soyledigim soyledigimi "
    "konu konusu konusunu bilgi bilgiyi not notu notunu kullanici user users owner sahibi lutfen artik forget delete "
    "remove this that it note fact please said has have had was were to and or with".split()
)
_LABEL = re.compile(r"^\[[^\]:]*:[^\]]*\]\s*")  # "[preference:Ali] ..." as remember_fact writes it
_ID = re.compile(r"\b[0-9a-f]{5}\b")
_ALL = frozenset({"all", "hepsi", "hepsini", "tumu", "tumunu", "ikisi", "ikisini", "both"})


class Store(Protocol):
    """A place where words are kept. `erase` gets a rule and asks it about every text, and whether it is a note.
    One that keeps notes, and not only talks, also has `notes() -> List[str]`."""

    def erase(self, meant: Callable[[str, bool], bool]) -> int: ...


@dataclass(frozen=True)
class Note:
    kept: str  # with its label "[kind:name] "

    @property
    def text(self) -> str:
        return _LABEL.sub("", self.kept).strip()

    @property
    def id(self) -> str:
        """The same words are the same note, wherever they are kept."""
        return hashlib.sha1(" ".join(_folded(self.text)).encode("utf-8")).hexdigest()[:5]


@dataclass(frozen=True)
class Erased:
    count: int  # texts, in all places together
    same: Callable[[str], bool]  # whether a text is about the forgotten thing
    broken: Tuple[str, ...]  # places that did not answer
    left: Tuple[Note, ...]  # what is still known about the subject


def content(text: str) -> str:
    """The words that say what a text is about."""
    return " ".join(word for word in subject_words(_LABEL.sub("", text)) if _folded(word)[0] not in _EMPTY_WORDS)


def _size(words: str) -> int:
    return len(words.split())


class Forgetting:
    def __init__(self, stores: Sequence[Store]) -> None:
        self._stores = stores

    def notes(self) -> List[Note]:
        kept = [Note(text) for store in self._stores if hasattr(store, "notes") for text in store.notes()]
        return list({note.id: note for note in kept if note.text}.values())

    def about(self, subject: str) -> List[Note]:
        """The notes that fit best; at least half of the words have to be in them."""
        words = content(subject)
        fits = [(shared_words(words, note.kept), note) for note in self.notes()] if words else []
        best = max((count for count, _ in fits), default=0)
        return [note for count, note in fits if count == best] if best and best * 2 >= _size(words) else []

    def choose(self, which: str, offered: List[Note]) -> List[Note]:
        """The ones meant by "a3f1c", "all" or some words."""
        ids = set(_ID.findall(str(which).lower()))
        named = [note for note in self.notes() if note.id in ids]
        if named or not which:
            return named
        if _ALL & set(_folded(which)):
            return offered
        words = content(which)
        fits = {note.id: shared_words(words, note.text) for note in offered}
        best = max(fits.values(), default=0)
        return [note for note in offered if best and fits[note.id] == best]

    def erase(self, chosen: List[Note], subject: str) -> Erased:
        gone = {note.id for note in chosen}
        rest = [note for note in self.about(subject) if note.id not in gone]
        same = _the_same_talk(chosen, rest, "" if rest else content(subject))

        def meant(text: str, is_note: bool) -> bool:
            return Note(text).id in gone if is_note else same(text)

        count, broken = 0, []
        for store in self._stores:
            try:
                count += store.erase(meant)
            except Exception as exc:
                note_failure(f"forgetting in {type(store).__name__}", exc, logger)
                broken.append(type(store).__name__)
        return Erased(count, same, tuple(broken), tuple(self.about(subject)))


def _the_same_talk(chosen: List[Note], rest: List[Note], subject: str) -> Callable[[str], bool]:
    """Whether a line of a talk is about one of the chosen notes, and not rather about one that stays."""
    wanted = [content(note.text) for note in chosen]
    staying = [content(note.text) for note in rest]

    def rule(line: str) -> bool:
        words = content(line)
        if not words:
            return False
        if subject and (shared_words(subject, line) == _size(subject) or shared_words(words, subject) == _size(words)):
            return True
        most = max((shared_words(note, line) for note in wanted), default=0)
        if not most or any(shared_words(note, line) >= most for note in staying):
            return False
        whole = any(shared_words(words, note) == _size(words) for note in wanted)  # "kahve" out of "kahveyi sever"
        return whole or any(shared_words(note, line) >= max(2, 0.6 * _size(note)) for note in wanted)

    return rule


def forgot_something(actions: Iterable[Mapping[str, Any]]) -> bool:
    """Whether the forgetting tool has deleted something in this turn; then the turn itself is not kept either."""
    return any(item.get("tool") == FORGET_TOOL and _said(item).startswith(DONE) for item in actions or ())


def _said(item: Mapping[str, Any]) -> str:
    result = item.get("result")
    return str(result.get("raw", result) if isinstance(result, Mapping) else result)


def listed(notes: Iterable[Note]) -> str:
    return "\n".join(f"- {note.id}: {note.text}" for note in list(notes)[:_MOST_LISTED])


__all__ = [
    "DONE", "FORGET_TOOL", "Erased", "Forgetting", "Note", "Store", "content", "forgot_something", "listed",
]
