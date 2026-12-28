"""The log as people want to read it: short sentences, one block for one conversation, repeats counted.

Four minutes of the real log had 974 lines; a third of them said that the same board was missing, and one sentence of
the user stood there four times. Terminal and web console both show what this module makes of it.
"""
from __future__ import annotations

import ast
import logging
import re
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Tuple

import yaml

from .event_bus import publish_event

_HEARD = re.compile(r"^Heard: (.+)", re.S)
_REPLY = re.compile(r"^\S+ SentryBOT Reply \[\w+\]: (.+)", re.S)
_TOOL = re.compile(r"^LLM called tool: (\w+)\((.*)\)$", re.S)
_TOOL_DONE = re.compile(r"^Tool (\w+) took (\d+) ms( and failed)?")
_SPOKEN = re.compile(r"^SpeechArbiter dispatching speech: '(.*)' \(lang=", re.S)
_TURN_DONE = re.compile(r"^Spoken turn (\w+), ms after the sentence: (.*)", re.S)
_PART = re.compile(r"^\s+(.+?): (?:YOK|SAHTE)\b", re.M)
_LEVELS = ((logging.ERROR, "error"), (logging.WARNING, "warn"), (0, ""))
_SO_FAR = re.compile(r"\s*\(\d+ so far\)")
_MOST_TEXT = 180
_NO_MODEL = "No answer from the model"
_BY_ITSELF = "Kendiliğinden: "  # the page knows these words too, see web/js/talk.js
_LATE_ANSWER_S = 3.0  # the answer of a shortcut is spoken right after its turn has ended


@dataclass
class Event:
    """One line, or with `you` one conversation."""

    id: int
    at: float
    module: str
    text: str = ""
    level: str = ""  # "", "warn", "error"
    count: int = 1
    detail: str = ""
    you: str = ""
    steps: List[Dict[str, Any]] = field(default_factory=list)
    answer: str = ""
    saying: str = ""  # the sentence that is being spoken
    first_s: Optional[float] = None  # until the first word
    heard_s: Optional[float] = None  # of this until the sentence was written down
    open: bool = False
    rev: int = 0

    @property
    def spoken(self) -> bool:
        """Somebody speaks here: a conversation, or the robot by itself."""
        return bool(self.you) or self.text.startswith(_BY_ITSELF)


Listener = Callable[[str, Event], None]


@lru_cache(maxsize=1)
def sentences() -> Dict[str, Any]:
    data = yaml.safe_load((Path(__file__).parent / "config" / "sentences.yml").read_text(encoding="utf-8"))
    data["rules"] = [(re.compile(rule["find"]), rule) for rule in data["rules"]]
    return data


def modules() -> Dict[str, Dict[str, str]]:
    return {key: {"name": item["name"], "color": item["color"]} for key, item in sentences()["modules"].items()}


@lru_cache(maxsize=512)
def module_of(logger_name: str) -> str:
    parts = logger_name.removeprefix("modules.").replace("/", ".").split(".")
    for part in parts:
        for key, item in sentences()["modules"].items():
            if part in item["loggers"]:
                return key
    return "sistem"


def _plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


def _tool_step(name: str, arguments: str) -> Optional[Dict[str, Any]]:
    told = sentences()["tools"].get(name, ["beyin", f"{name} aracını kullandı"])
    if not told:
        return None
    try:
        values = ast.literal_eval(arguments)
    except (ValueError, SyntaxError):
        values = {}
    text = re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1)) or ""), told[1]).rstrip(": ")
    return {"module": told[0], "text": text[:_MOST_TEXT], "s": None, "failed": False, "tool": name}


class Story:
    def __init__(self, keep: int = 400, repeat_within_s: float = 600.0) -> None:
        self._events: Deque[Event] = deque(maxlen=keep)
        self._repeat_within_s = repeat_within_s
        self._lock = threading.RLock()
        self._listeners: List[Listener] = []
        self._turns: Dict[str, Event] = {}
        self._turn: Optional[Event] = None
        self._said: List[str] = []
        self._last_said = ""
        self._late: Optional[Event] = None  # its turn has ended, its answer was not heard yet
        self.model_is_gone = False  # the last question that needed the language model did not reach it
        self._ids = self._rev = 0

    # --- for those who show it -----------------------------------------------------------------------------------

    def listen(self, listener: Listener) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    def since(self, rev: int = 0, most: int = 200) -> Tuple[int, List[Dict[str, Any]]]:
        """What is new or changed after `rev`, and the number to ask with next time."""
        with self._lock:
            return self._rev, [asdict(event) for event in self._events if event.rev > rev][-most:]

    def current(self) -> Optional[Event]:
        """The conversation that is not finished yet."""
        with self._lock:
            return self._turn if self._turn is not None and self._turn.open else None

    @property
    def saying(self) -> str:
        """The sentence that was handed to the voice last."""
        with self._lock:
            return self._last_said

    # --- for the log ---------------------------------------------------------------------------------------------

    def feed(self, logger_name: str, level: int, message: str, at: float, turn: str = "", trace: str = "") -> None:
        if level < logging.INFO:
            return
        with self._lock:
            if level < logging.WARNING and self._conversation(message, at, turn):
                return
            self.model_is_gone = self.model_is_gone or message.startswith(_NO_MODEL)
            self._line(logger_name, level, message, at, trace)

    def _conversation(self, message: str, at: float, turn: str) -> bool:
        if found := _HEARD.match(message):
            self._close(self._turn)
            self._turn = self._add(Event(0, at, "duyma", you=found[1].strip(), open=True))
            self._said = []
            if turn:
                self._turns = {**dict(list(self._turns.items())[-8:]), turn: self._turn}
            self._tell("heard", self._turn)
        elif found := _TOOL.match(message):
            self._step(found[1], found[2])
        elif found := _TOOL_DONE.match(message):
            self._step_took(found[1], int(found[2]) / 1000.0, bool(found[3]))
        elif found := _SPOKEN.match(message):
            self._spoken(found[1].strip(), at)
        elif found := _REPLY.match(message):
            self.model_is_gone = False
            if self._turn is not None:
                self._turn.answer = found[1].strip()
                self._changed(self._turn)
        elif found := _TURN_DONE.match(message):
            self._turn_done(self._turns.get(found[1]) or self._turn, found[2])
        else:
            return False
        return True

    def _step(self, name: str, arguments: str) -> None:
        step = _tool_step(name, arguments)
        if step is None or self._turn is None:
            return
        self._turn.steps.append(step)
        self._changed(self._turn)
        self._tell("step", self._turn)

    def _step_took(self, name: str, seconds: float, failed: bool) -> None:
        steps = self._turn.steps if self._turn is not None else []
        for step in reversed(steps):
            if step["tool"] == name and step["s"] is None:
                step["s"], step["failed"] = round(seconds, 2), failed
                self._changed(self._turn)
                return

    def _spoken(self, sentence: str, at: float) -> None:
        self._last_said = sentence
        turn = self._turn
        if turn is not None and (turn.open or (not turn.answer and at - turn.at < 30.0)):
            self._said.append(sentence)
            turn.saying = sentence
            self._changed(turn)
            if turn is self._late:
                self._close(turn)
            elif not turn.open:
                self._answer_with_what_was_said(turn)
                self._tell("done", turn)
            return
        if turn is not None and _plain(sentence) in _plain(f"{turn.answer} {' '.join(self._said)}"):
            return
        last = self._events[-1] if self._events else None
        if last is not None and last.text.startswith(_BY_ITSELF) and at - last.at < 8.0:
            last.text = f"{last.text} {sentence}"[:_MOST_TEXT]
            self._changed(last)
            return
        self._tell("line", self._add(Event(0, at, "ses", f"{_BY_ITSELF}{sentence}")))

    def _turn_done(self, turn: Optional[Event], stages: str) -> None:
        if turn is None:
            return
        try:
            times = ast.literal_eval(stages)
        except (ValueError, SyntaxError):
            times = {}
        if "tts.chunk_start" in times:
            turn.first_s = round(times["tts.chunk_start"] / 1000.0, 1)
        if "speech.answering" in times:
            turn.heard_s = round(times["speech.answering"] / 1000.0, 1)
        turn.detail = "\n".join(f"{name} {ms:.0f} ms" for name, ms in times.items() if isinstance(ms, (int, float)))
        if turn is self._turn and turn.open and not (turn.answer or self._said):
            self._wait_for_the_answer(turn)
        else:
            self._close(turn)

    def _wait_for_the_answer(self, turn: Event) -> None:
        def give_up() -> None:
            with self._lock:
                self._close(turn)

        self._late = turn
        self._changed(turn)
        timer = threading.Timer(_LATE_ANSWER_S, give_up)
        timer.daemon = True
        timer.start()

    def _answer_with_what_was_said(self, turn: Event) -> None:
        if not turn.answer and turn is self._turn:
            turn.answer = " ".join(self._said)

    def _close(self, turn: Optional[Event]) -> None:
        if turn is None or not turn.open:
            return
        turn.open, turn.saying = False, ""
        self._late = None if turn is self._late else self._late
        self._answer_with_what_was_said(turn)
        self._changed(turn)
        self._tell("done", turn)

    def _line(self, logger_name: str, level: int, message: str, at: float, trace: str) -> None:
        rule, groups = self._rule(message)
        if rule.get("hide") or (not rule and level < logging.WARNING):
            return
        severity = next(name for least, name in _LEVELS if level >= least)
        first_line = _SO_FAR.sub("", message.strip().splitlines()[0] if message.strip() else "?")
        text = self._say(rule["say"], groups, message) if rule else first_line[:_MOST_TEXT]
        event = Event(
            0, at, rule.get("module") or module_of(logger_name), text, rule.get("level", severity),
            detail=f"{logger_name}: {message}{chr(10) + trace if trace else ''}"[:4000],
        )
        same = next((old for old in reversed(self._events) if self._is_repeat(old, event)), None)
        if same is None:
            self._tell("line", self._add(event))
            return
        same.count, same.at, same.detail = same.count + 1, at, event.detail
        self._changed(same)
        self._tell("repeat", same)

    @staticmethod
    def _rule(message: str) -> Tuple[Mapping[str, Any], Tuple[Any, ...]]:
        for pattern, rule in sentences()["rules"]:
            if found := pattern.search(message):
                return rule, found.groups()
        return {}, ()

    @staticmethod
    def _say(sentence: str, groups: Tuple[Any, ...], message: str) -> str:
        words = sentences()["words"]
        for number, value in enumerate(groups, 1):
            sentence = sentence.replace(f"{{{number}}}", str(words.get(value, value)))
        return sentence.replace("{missing}", ", ".join(_PART.findall(message)) or "yok")[:_MOST_TEXT]

    def _is_repeat(self, old: Event, new: Event) -> bool:
        return not old.you and (old.module, old.level, old.text) == (new.module, new.level, new.text) and (
            new.at - old.at < self._repeat_within_s
        )

    def _add(self, event: Event) -> Event:
        self._ids += 1
        event.id = self._ids
        self._changed(event)
        self._events.append(event)
        return event

    def _changed(self, event: Optional[Event]) -> None:
        if event is not None:
            self._rev += 1
            event.rev = self._rev

    def _tell(self, what: str, event: Event) -> None:
        for listener in list(self._listeners):
            listener(what, event)


class StoryHandler(logging.Handler):
    """Hands every record to the story. Whatever goes wrong here must not stop the program that logs."""

    def __init__(self, level: int = logging.INFO, story: Optional[Story] = None) -> None:
        super().__init__(level=level)
        self.story = story or get_story()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            trace = logging.Formatter().formatException(record.exc_info) if record.exc_info else ""
            turn = str(getattr(record, "turn", "") or "")
            self.story.feed(record.name, record.levelno, record.getMessage(), record.created or time.time(), turn, trace)
        except Exception:
            self.handleError(record)


def _publish(what: str, event: Event) -> None:
    """The older pages read the event bus."""
    if what in {"line", "done"}:
        status = {"warn": "WARN", "error": "ERROR"}.get(event.level, "INFO")
        text = f"{event.you} → {event.answer}" if event.you else event.text
        publish_event(modules()[event.module]["name"], text, level=status, status=status)


_STORY: Optional[Story] = None


def get_story() -> Story:
    global _STORY
    if _STORY is None:
        _STORY = Story()
        _STORY.listen(_publish)
    return _STORY


__all__ = ["Event", "Story", "StoryHandler", "get_story", "module_of", "modules", "sentences"]
