"""What was said and done so far, in the form the LLM gets it back with the next question."""
from __future__ import annotations

from dataclasses import dataclass, fields
import logging
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional

from modules.agent_core.services.agent_translation import split_companion_suffix
from modules.agent_core.services.forgetting import Erased, listed
from modules.common.persistence import JSONBackend, PersistenceConfig
from modules.common.persona_scope import DEFAULT_PERSONA_ID, normalize_persona_id

logger = logging.getLogger("agent.history")

_TOOL_RESULT_CHARS = 700
_LINE_CHARS = 160
_WHOLE_TURNS = 2  # the last questions keep the tools that were used for them

EARLIER = "earlier"  # role of the first message: what the person said before the part that is still there word by word
Message = Dict[str, Any]


@dataclass(frozen=True)
class HistoryRoom:
    """How much of a talk the model gets again; `agent.history` in the settings."""

    chars: int = 8000  # about 2700 tokens
    earlier_chars: int = 1500
    gap_s: float = 1800.0  # after such a silence the model is told how much time has passed
    keep_h: float = 12.0  # a talk goes on after a restart when it is not older
    path: str = ""

    @classmethod
    def of(cls, cfg: Mapping[str, Any]) -> "HistoryRoom":
        return cls(**{f.name: type(f.default)(cfg[f.name]) for f in fields(cls) if cfg.get(f.name) is not None})


def turns_of(history: List[Message]) -> List[List[Message]]:
    """A question and everything that followed it, as one."""
    turns: List[List[Message]] = []
    for message in history:
        if message.get("role") == "user" or not turns:
            turns.append([])
        turns[-1].append(message)
    return turns


def _size(messages: List[Message]) -> int:
    return sum(len(str(msg.get("content") or "")) + len(str(msg.get("tool_calls") or "")) for msg in messages)


def _only_words(turn: List[Message]) -> List[Message]:
    said = [{k: v for k, v in msg.items() if k != "tool_calls"} for msg in turn if msg.get("role") != "tool"]
    return [msg for msg in said if str(msg.get("content") or "").strip()]


def _told(turn: List[Message]) -> List[str]:
    """What the person said in a turn; one or two words mean nothing without the answer."""
    said = [split_companion_suffix(m.get("content"))[0] for m in turn if m.get("role") == "user" and not m.get("event")]
    return [" ".join(words.split())[:_LINE_CHARS] for words in said if len(words.split()) > 2]


def shortened(history: List[Message], room: HistoryRoom) -> List[Message]:
    """Half of the room at once when it is full: one message per question would change the start of every prompt."""
    if _size(history) <= room.chars:
        return history
    told = [line for msg in history if msg.get("role") == EARLIER for line in msg["content"].splitlines()]
    turns = turns_of([msg for msg in history if msg.get("role") != EARLIER])
    turns = [*map(_only_words, turns[:-_WHOLE_TURNS]), *turns[-_WHOLE_TURNS:]]
    while len(turns) > 1 and sum(map(_size, turns)) > room.chars // 2:
        told += _told(turns.pop(0))
    while told and len("\n".join(told)) > room.earlier_chars:
        told.pop(0)
    begin = [{"role": EARLIER, "content": "\n".join(told)}] if told else []
    return begin + [msg for turn in turns for msg in turn]


def _without(history: List[Message], same: Callable[[str], bool]) -> List[Message]:
    """The talk without the questions and answers that were about it."""
    kept: List[Message] = []
    for turn in turns_of(history):
        if turn[0].get("role") == EARLIER:
            lines = [line for line in turn[0]["content"].splitlines() if not same(line)]
            kept += [{"role": EARLIER, "content": "\n".join(lines)}] if lines else []
        elif not any(same(str(msg.get("content") or "")) for msg in turn):
            kept += turn
    return kept


def after_forgetting(history: List[Message], erased: Erased) -> List[Message]:
    """The last question is the request itself, and it names what is to be forgotten; only what is still known stays,
    for "that one too"."""
    before = [msg for turn in turns_of(history)[:-1] for msg in turn]
    left = f" Notes about the same that are still known:\n{listed(erased.left)}" if erased.left else ""
    return [
        *_without(before, erased.same),
        {"role": "user", "content": "[The person asked you to forget something.]", "event": True},
        {"role": "assistant", "content": f"[It is deleted.{left}]"},
    ]


def _later(seconds: float) -> str:
    for unit, length in (("day", 86400), ("hour", 3600)):
        if seconds >= length:
            count = int(seconds // length)
            return f"{count} {unit}{'s' if count > 1 else ''} later"
    return f"{int(seconds // 60)} minutes later"


def _left_over(kept: Any, room: HistoryRoom) -> List[Message]:
    """A talk from the disk, up to its last answer; nothing when it is old or unreadable."""
    try:
        if time.time() - float(kept["at"]) > room.keep_h * 3600.0:
            return []
        messages = [dict(msg) for msg in kept["messages"] if msg["role"] and isinstance(msg.get("content"), str)]
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("a kept talk cannot be read: %s", exc)
        return []
    while messages and messages[-1]["role"] != "assistant":
        messages.pop()
    return messages


class AgentHistoryMixin:
    """Conversation history of AgentOrchestrator.

    A message may carry `bridge`: the English original of a translated answer. Sending the model its own
    words back saves a translation and lets Ollama reuse the work it did while writing them. `event` marks
    something that happened instead of being said, `later` how long nobody had spoken before.
    """

    chat_history: List[Message]
    history_room: HistoryRoom = HistoryRoom()
    _talk_disk: Optional[JSONBackend] = None
    _talked_at: float = 0.0

    def _init_chat_history(self, agent_cfg: Dict[str, Any]) -> None:
        self._history_lock = threading.RLock()
        self.chat_history = []
        self.history_room = room = HistoryRoom.of(agent_cfg.get("history") or {})
        if not room.path:
            return
        self._talk_disk = disk = JSONBackend(PersistenceConfig(backend="json", path=room.path, save_interval_s=1.0))
        self._persona_histories = {who: _left_over(disk.get(who), room) for who in disk.keys()}
        self.chat_history = self._persona_histories.get(self._who_talks(), [])
        if self.chat_history:
            self._talked_at = float(disk.get(self._who_talks())["at"])  # type: ignore[index]

    def _who_talks(self) -> str:
        return normalize_persona_id(getattr(self, "active_persona", None) or DEFAULT_PERSONA_ID)

    def _ensure_history_lock(self) -> threading.RLock:
        lock = getattr(self, "_history_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._history_lock = lock
        return lock

    def _get_history_snapshot(self) -> List[Message]:
        with self._ensure_history_lock():
            return [dict(m) for m in getattr(self, "chat_history", [])]

    def _set_history(self, history: List[Message]) -> None:
        """Call with the lock held."""
        self.chat_history = history
        self._keep_on_disk(self._who_talks(), history, self._talked_at)

    def _keep_on_disk(self, who: str, history: List[Message], at: float) -> None:
        if self._talk_disk is not None:
            self._talk_disk.set(who, {"at": at, "messages": list(history)})

    def _append_history(
        self, role: str, content: str, tool_calls=None, tool_name=None, bridge: str = "", event: bool = False
    ) -> None:
        msg: Message = {"role": role, "content": content}
        if tool_calls is not None:
            msg["tool_calls"] = tool_calls
        if tool_name is not None:
            msg["name"] = tool_name
        if bridge and bridge != content:
            msg["bridge"] = bridge
        if event:
            msg["event"] = True
        with self._ensure_history_lock():
            now = time.time()
            if role == "user" and self.chat_history and now - self._talked_at >= self.history_room.gap_s > 0.0:
                msg["later"] = _later(now - self._talked_at)
            self._talked_at = now
            self._set_history(shortened([*self.chat_history, msg], self.history_room))

    def told_in_this_talk(self) -> List[str]:
        """What the person said so far, oldest first; the last one is the question that is being answered."""
        history = self._get_history_snapshot()
        earlier = [line for msg in history if msg.get("role") == EARLIER for line in msg["content"].splitlines()]
        return earlier + _told(history)

    def remember_own_words(self, text: str) -> None:
        """Something the robot said without being asked: the next answer may well be about it."""
        if str(text or "").strip():
            self._append_history("assistant", str(text).strip())

    def _remember_tool_use(self, turn_messages: List[Message]) -> None:
        """Keep which tools were used and what they found, so that the next question can build on it."""
        for msg in turn_messages:
            if msg.get("tool_calls"):
                self._append_history("assistant", str(msg.get("content") or ""), tool_calls=msg["tool_calls"])
            elif msg.get("role") == "tool":
                self._append_history("tool", str(msg.get("content") or "")[:_TOOL_RESULT_CHARS], tool_name=msg.get("name"))

    def _close_unwanted(self, prompt: str, turn_messages: List[Message], said: List[str]) -> None:
        """An answer was cut short on purpose. Left open, its question would be answered again with the next one."""
        if not said:
            self._drop_unanswered(prompt)
            return
        self._remember_tool_use(turn_messages)
        self._append_history("assistant", " ".join(said).rstrip(" .,!?") + "...")

    def _drop_unanswered(self, prompt: str) -> None:
        with self._ensure_history_lock():
            last = self.chat_history[-1] if self.chat_history else {}
            if last.get("role") == "user" and last.get("content") == prompt:
                self._set_history(self.chat_history[:-1])

    def _forget_in_history(self, erased: Erased) -> None:
        """In the talks with every persona."""
        with self._ensure_history_lock():
            self._set_history(after_forgetting(self.chat_history, erased))
            others = getattr(self, "_persona_histories", None) or {}
            for who in others.keys() - {self._who_talks()}:
                others[who] = _without(others[who], erased.same)
                kept = self._talk_disk.get(who) if self._talk_disk is not None else None
                self._keep_on_disk(who, others[who], kept["at"] if isinstance(kept, dict) else self._talked_at)

    def _close_history(self) -> None:
        if self._talk_disk is not None:
            self._talk_disk.close()


def for_the_model(history: List[Message]) -> List[Message]:
    """History as chat messages: no private keys, and words said in two breaths become one message."""
    out: List[Message] = []
    for item in history:
        if item.get("role") == EARLIER:
            continue
        msg = {k: v for k, v in item.items() if k not in ("bridge", "event", "later")}
        if item.get("later"):
            msg["content"] = f"[{item['later']}]\n{msg.get('content', '')}"
        if out and msg.get("role") == "user" and out[-1].get("role") == "user":
            out[-1] = {**out[-1], "content": f"{out[-1].get('content', '')}\n{msg.get('content', '')}"}
        else:
            out.append(msg)
    return out


def earlier_words(history: List[Message]) -> str:
    """For the end of the system prompt: it changes only when the talk was shortened."""
    said = next((msg["content"] for msg in history if msg.get("role") == EARLIER), "")
    return "\n\n[Earlier in this talk the person said]\n- " + said.replace("\n", "\n- ") if said else ""


__all__ = [
    "AgentHistoryMixin", "EARLIER", "HistoryRoom", "after_forgetting", "earlier_words", "for_the_model", "shortened", "turns_of",
]
