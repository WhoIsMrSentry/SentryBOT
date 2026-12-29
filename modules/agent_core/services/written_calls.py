"""What an answer contains besides the words to say: the feeling on its first line, and written tool calls.

The robot asks the model to begin with one word for its feeling ("joy"); a proper express_emotion call says
the same with sixty tokens and makes the answer more than half a second later. Gemma also writes other tool calls
into the text now and then, `set_lights{color:[255,0,0],effect:<|"|>SOLID<|"|>}` or
`set_lights(effect="SOLID", color="blue")`; without this the robot reads them aloud, or says that the light
is blue while it stays off.
"""
from __future__ import annotations

import ast
import json
import logging
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from modules.common.emotion_vocab import get_vocab

logger = logging.getLogger("agent.orchestrator")

_QUOTE = '<|"|>'
_OPEN, _CLOSE, _CALL = "<|tool_call>", "<tool_call|>", "call:"
_LEAD_IN = rf"(?:{re.escape(_OPEN)})?(?:{_CALL})?"
_CLOSING = re.compile(re.escape(_CLOSE))
_LAST_WORD = re.compile(rf"{_LEAD_IN}(\w*)$")
_WORDS = {"true": True, "false": False}  # null and none become None
_LONE_WORD = re.compile(r"[a-z]+")
_BARE_KEY = re.compile(r"([{,]\s*)([A-Za-z_]\w*)\s*:")
FEELING_TOOL = "express_emotion"


def _arguments(written: str) -> Optional[Dict[str, Any]]:
    """`{a:<|"|>b<|"|>,c:1}` or `(a="b", c=1)` as a dictionary; None if it cannot be read: never guess."""
    return _like_python(written) if written.startswith("(") else _like_json(written)


def _like_python(written: str) -> Optional[Dict[str, Any]]:
    try:
        call = ast.parse("call" + re.sub(r"\s+", " ", written), mode="eval").body
        if not isinstance(call, ast.Call) or call.args:
            return None
        return {str(word.arg): _WORDS.get(getattr(word.value, "id", None)) if isinstance(word.value, ast.Name)
                else ast.literal_eval(word.value) for word in call.keywords}
    except (SyntaxError, ValueError):
        return None


def _like_json(written: str) -> Optional[Dict[str, Any]]:
    parts = written.split(_QUOTE)
    parts[0::2] = [_BARE_KEY.sub(r'\1"\2":', part) for part in parts[0::2]]
    parts[1::2] = [json.dumps(part, ensure_ascii=False) for part in parts[1::2]]
    try:
        found = json.loads("".join(parts))
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def _closing(text: str, start: int) -> int:
    """Where the bracket opened at `start` is closed, -1 if it is still open. Those inside strings do not count."""
    depth, at, quote = 0, start, ""
    steps, quotes = ({"(": 1, ")": -1}, ('"', "'")) if text[start] == "(" else ({"{": 1, "}": -1}, (_QUOTE, '"'))
    while at < len(text):
        here = next((q for q in quotes if text.startswith(q, at)), "")
        if here and quote in ("", here):
            quote = "" if quote else here
            at += len(here)
            continue
        if not quote:
            depth += steps.get(text[at], 0)
            if depth == 0:
                return at
        at += 1
    return -1


def feeling_rule() -> str:
    """What the model is told, so that it does what this module reads."""
    feelings = ", ".join(str(emotion) for emotion in get_vocab().all_canonical())
    return (
        "FEELING LINE: The first line of every answer is only your feeling, as one lower case English word: "
        f"{feelings}. Your face and lights show it at once; it is never said aloud. "
        "Then a new line and your answer. Your own feeling needs no tool."
    )


class WrittenCalls:
    """Reads an answer piece by piece: `feed` returns what may be said.

    `feeling` is known as soon as the first line is complete, `calls` collects the tool calls.
    """

    def __init__(self, tools: Optional[Iterable[Dict[str, Any]]], other_names: Iterable[str] = ()) -> None:
        """`other_names`: tools that were not offered this time. The model writes those too, it read of them before."""
        self.calls: List[Dict[str, Any]] = []
        self.feeling = ""
        offered = [str((tool.get("function") or {}).get("name") or "") for tool in tools or []]
        self._names = [name for name in dict.fromkeys([*offered, *other_names]) if name] or [FEELING_TOOL]
        self._call = re.compile(rf"{_LEAD_IN}\b({'|'.join(map(re.escape, self._names))})(?=[{{(])")
        self._waiting = ""
        self._at_start = True

    def feed(self, piece: str) -> str:
        self._waiting += piece
        if self._at_start and not self._read_first_line():
            return ""
        said = self._take_calls()
        held = self._may_become_a_call(self._waiting)
        said += self._waiting[: len(self._waiting) - held]
        self._waiting = self._waiting[len(self._waiting) - held :]
        return _CLOSING.sub("", said)

    def finish(self, is_answer: bool = True) -> str:
        """The rest, once the answer is complete. A call that was never finished is neither run nor said.

        `is_answer` is False when the words only came along with a tool call.
        """
        if self._at_start:
            self._read_first_line(complete=True, is_answer=is_answer)
        said, rest = self._take_calls(), self._waiting
        self._waiting = ""
        unfinished = self._call.search(rest)
        if unfinished:
            logger.warning("Tool call broke off in the middle: %s", unfinished.group(1))
            rest = rest[: unfinished.start()]
        return _CLOSING.sub("", said + self._take_a_bare_name(rest))

    def _take_a_bare_name(self, rest: str) -> str:
        """An answer that ends in `ask_vlm_about_scene` means the call; nobody says such a word."""
        last = _LAST_WORD.search(rest)
        if not last or "_" not in last.group(1) or last.group(1) not in self._names:
            return rest
        self._add(last.group(1), {})
        return rest[: last.start()]

    def _read_first_line(self, complete: bool = False, is_answer: bool = True) -> bool:
        """Take off a first line that is only a feeling. False: too early to tell.

        The model sometimes invents one ("idle"), which is not said either. But an unknown word with nothing
        after it is the whole answer: "evet", "tamam".
        """
        line, newline, rest = self._waiting.lstrip().partition("\n")
        word, rest = line.strip(), rest.lstrip()
        alone = bool(_LONE_WORD.fullmatch(word))
        known = alone and get_vocab().is_known(word)
        if not complete and (not word or (alone and not rest and not (known and newline))):
            return False
        if known or (alone and (rest or not is_answer)):
            self.feeling = str(get_vocab().canonical(word)) if known else ""
            self._waiting = rest
        self._at_start = False
        return True

    def _take_calls(self) -> str:
        said = ""
        while found := self._call.search(self._waiting):
            end = _closing(self._waiting, found.end())
            if end < 0:
                break
            said += self._waiting[: found.start()]
            arguments = _arguments(self._waiting[found.end() : end + 1])
            if arguments is None:
                logger.warning("Tool call cannot be read: %s", found.group(1))
            else:
                self._add(found.group(1), arguments)
            self._waiting = self._waiting[end + 1 :]
        return said

    def _may_become_a_call(self, text: str) -> int:
        """How many characters at the end must wait, because they can be the beginning of a call."""
        open_call = self._call.search(text)
        if open_call:
            return len(text) - open_call.start()
        for marker in (_OPEN, _CLOSE):
            for length in range(len(marker) - 1, 0, -1):
                if text.endswith(marker[:length]):
                    return length
        last = _LAST_WORD.search(text)
        if last and any(name.startswith(last.group(1)) for name in (*self._names, _CALL)):
            return len(last.group())
        return 0

    def _add(self, name: str, arguments: Dict[str, Any]) -> None:
        self.calls.append({"function": {"name": name, "arguments": arguments}})


def read_answer(
    text: str, tools: Optional[Iterable[Dict[str, Any]]], is_answer: bool = True, other_names: Iterable[str] = ()
) -> Tuple[str, WrittenCalls]:
    """The same for an answer that is already complete: what may be said, and the reader with the rest."""
    reader = WrittenCalls(tools, other_names)
    return (reader.feed(text) + reader.finish(is_answer)).strip(), reader


def only_feelings(calls: Iterable[Any]) -> bool:
    """True if nothing but a silent emotion is shown: then the words next to it are already the answer.

    Words next to any other tool must wait; they were written before the model knew what the tool found.
    """
    for call in calls:
        function = call.get("function") or {}
        if function.get("name") != FEELING_TOOL or (function.get("arguments") or {}).get("text"):
            return False
    return True


__all__ = ["FEELING_TOOL", "WrittenCalls", "feeling_rule", "only_feelings", "read_answer"]
