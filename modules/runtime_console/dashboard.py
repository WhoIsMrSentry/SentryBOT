"""The story of the log on a plain terminal: one colour for each module, one block for each conversation."""
from __future__ import annotations

import logging
import os
import re
import shutil
import sys
import textwrap
import time
from typing import Any, List, Optional, TextIO

from .config_loader import load_config
from .story import Event, Story, StoryHandler, modules

_GREY, _INK, _WARN, _ERROR, _YOU, _ROBOT = "#8b96a5", "#ffffff", "#ffd166", "#ff5d5d", "#eef3f5", "#38c8ff"
_SIGNS = {"warn": ("⚠ ", _WARN), "error": ("✖ ", _ERROR)}
_NAME_WIDTH = 9
_TEXT_AT = 8 + 2 + _NAME_WIDTH + 1  # time, two spaces, name, space
_ANSI = re.compile(r"\033\[[\d;]*m")


def _seconds(value: Optional[float]) -> str:
    return "" if value is None else f"{value:.1f}".replace(".", ",") + " sn"


def _rgb(color: str) -> str:
    return ";".join(str(int(color[i : i + 2], 16)) for i in (1, 3, 5))


class TerminalStory:
    """Prints what the story tells. What has been printed cannot change, so a conversation is written when it ends."""

    def __init__(self, stream: Optional[TextIO] = None, *, colors: bool = True, max_width: int = 120) -> None:
        self._stream, self._colors, self._max_width = stream, colors, max_width
        self._modules = modules()
        self._waiting: List[Event] = []
        self._in_turn = False
        self._last = ""

    def __call__(self, what: str, event: Event) -> None:
        if what == "heard":
            self._in_turn = True
            self._gap()
            self._row(event.at, "Siz", event.you, badge=_YOU, bar=True)
        elif what == "done":
            self._answer(event)
        elif what == "line" or (what == "repeat" and event.count in (10, 100, 1000)):
            if self._in_turn and event.level != "error":  # nothing between a question and its answer
                self._waiting.append(event)
            else:
                self._line(event)

    def _answer(self, turn: Event) -> None:
        for step in turn.steps:
            look = self._modules[step["module"]]
            self._row(None, look["name"], step["text"] + (" (olmadı)" if step["failed"] else ""), color=look["color"], ink=_GREY, right=_seconds(step["s"]), bar=True)
        self._row(None, "Robot", turn.answer or "(cevap vermedi)", badge=_ROBOT, right=_seconds(turn.first_s), bar=True)
        self._gap()
        self._in_turn = False
        waiting, self._waiting = self._waiting, []
        for event in waiting:
            self._line(event)

    def _line(self, event: Event) -> None:
        look = self._modules[event.module]
        sign, ink = _SIGNS.get(event.level, ("", _INK))
        many = f"{event.count} kez" if event.count > 1 else ""
        self._row(event.at, look["name"], sign + event.text, color=look["color"], ink=ink, right=many)

    def _row(
        self, at: Optional[float], name: str, text: str, *, color: str = _GREY, badge: str = "", ink: str = _INK,
        right: str = "", bar: bool = False,
    ) -> None:
        room = max(20, min(self._max_width, shutil.get_terminal_size((self._max_width, 24)).columns) - _TEXT_AT - 14)
        clock = time.strftime("%H:%M:%S", time.localtime(at)) if at is not None else " " * 8
        tag = self._paint(f" {name} ", badge, back=True) if badge else self._paint(f" {name} ", color, bold=True)
        gap = " " * (_NAME_WIDTH + 1 - len(name) - 2)
        edge = self._paint("▎" if bar else " ", _GREY)
        for number, part in enumerate(textwrap.wrap(text, room) or [""]):
            head = f"{edge}{self._paint(clock, _GREY)} {tag}{gap}" if number == 0 else edge + " " * _TEXT_AT
            tail = " " * (room - len(part) + 2) + self._paint(right, _GREY) if right and number == 0 else ""
            self._write(head + self._paint(part, ink, bold=ink == _INK and bar) + tail)

    def _paint(self, text: str, color: str, *, bold: bool = False, back: bool = False) -> str:
        if not self._colors or not text.strip():
            return text
        look = f"48;2;{_rgb(color)};30" if back else f"38;2;{_rgb(color)}" + (";1" if bold else "")
        return f"\033[{look}m{text}\033[0m"

    def _gap(self) -> None:
        if self._last:
            self._write("")

    def _write(self, text: str) -> None:
        self._last, out = text, self._stream or sys.stdout
        try:
            out.write(text + "\n")
        except UnicodeEncodeError:
            code = getattr(out, "encoding", None) or "ascii"
            out.write(text.encode(code, errors="replace").decode(code) + "\n")
        except ValueError:  # the terminal has been closed
            return
        out.flush()


def _wants_colors(setting: bool) -> bool:
    if not setting or os.getenv("NO_COLOR"):
        return False
    if os.name == "nt":
        os.system("")  # an old Windows console starts to understand colours with this
    return bool(getattr(sys.stdout, "isatty", lambda: False)()) or bool(os.getenv("FORCE_COLOR"))


class RuntimeConsoleLogHandler(StoryHandler):
    """Feeds the story and prints it. The full technical text goes to logs/sentry.log."""

    def __init__(self, level: int | str = logging.INFO, story: Optional[Story] = None, **settings: Any) -> None:
        super().__init__(level=level, story=story)
        cfg = load_config(settings)
        terminal = TerminalStory(
            colors=_wants_colors(bool(cfg["colors"])), max_width=int(cfg["max_message_width"])
        )
        self._stop_printing = self.story.listen(terminal)

    def close(self) -> None:
        self._stop_printing()
        super().close()


__all__ = ["RuntimeConsoleLogHandler", "TerminalStory"]
