"""How the robot stood when something happened: pressing a line of the log shows the robot as it was then.

A line is written in the middle of anything, often with a lock held, so nothing is read there. Its number goes into a
queue, and one thread takes the picture right after. A conversation gets a new picture whenever the robot goes over to
something else: it listens, thinks, looks for a thing, speaks.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Tuple

from ..story import Event, Story
from .stage import Robot, fast_picture

_QUIET = {"bosta", "bakiyor", "takip", "uyuyor"}  # what the robot goes back to when a conversation is over
_MOST_PICTURES = 12  # of one conversation
_LONGEST_TALK_S = 120.0
_STILL_SPEAKS_S = 2.0  # an answer can begin to sound a moment after its turn has ended
logger = logging.getLogger("runtime_console.moments")


class Moments:
    def __init__(self, started: Mapping[str, Any], cfg: Mapping[str, Any], story: Optional[Story] = None) -> None:
        self._robot = Robot(started, story)
        self._keep, self._look_every_s = int(cfg["keep"]), float(cfg["look_every_s"])
        self._taken: "OrderedDict[int, List[Dict[str, Any]]]" = OrderedDict()
        self._lines: "queue.SimpleQueue[Tuple[int, bool]]" = queue.SimpleQueue()
        self._talk = 0  # the conversation that is being followed
        self._talk_since = self._busy_at = 0.0
        self._eyes: Optional[str] = None

    def start(self) -> None:
        self._robot.story.listen(self._happened)
        threading.Thread(target=self._watch, daemon=True, name="console-moments").start()

    def of(self, line: int) -> List[Dict[str, Any]]:
        """The pictures of one line, oldest first; empty when none was taken or it is too long ago."""
        return list(self._taken.get(line, ()))

    def _happened(self, _what: str, event: Event) -> None:
        self._lines.put((event.id, event.spoken))

    def _watch(self) -> None:
        while True:
            try:
                line, talk = self._lines.get(timeout=self._look_every_s if self._talk else None)
            except queue.Empty:
                line, talk = self._talk, True
            try:
                self.take(line, talk)
            except Exception:  # quiet: a warning here would be a new line of the log, and that one a new picture
                logger.debug("No picture of this moment.", exc_info=True)
                self._talk = 0

    def take(self, line: int, talk: bool = False) -> None:
        now = time.time()
        if talk and line != self._talk:
            self._talk, self._talk_since, self._busy_at = line, now, now
        picture = fast_picture(self._robot, now)
        eyes = self._robot.eyes()
        self._eyes = self._eyes if eyes == self._eyes else eyes  # the same text once in the memory, not 400 times
        self._put(line, {**picture, "eyes": self._eyes}, talk)
        if self._robot.story.current() is not None or picture["state"] not in _QUIET:
            self._busy_at = now
        if now - self._busy_at > _STILL_SPEAKS_S or now - self._talk_since > _LONGEST_TALK_S:
            self._talk = 0

    def _put(self, line: int, picture: Dict[str, Any], talk: bool) -> None:
        pictures = self._taken.setdefault(line, [])
        if not talk:
            pictures[:] = [picture]  # of a repeated line the last time
        elif not pictures or (picture["state"] not in _QUIET | {pictures[-1]["state"]} and len(pictures) < _MOST_PICTURES):
            pictures.append(picture)
        while len(self._taken) > self._keep:
            self._taken.popitem(last=False)


__all__ = ["Moments"]
