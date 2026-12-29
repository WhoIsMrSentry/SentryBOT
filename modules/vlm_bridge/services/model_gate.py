"""One place decides when the camera model on the PC is asked, and who goes first.

The PC answers one request at a time, and the same graphics card also writes the spoken answers. So somebody who waits
for an answer always goes first: a look the robot takes for itself is dropped in the middle, also when a person only
starts to talk, and it is taken again later.
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, Optional

QUESTION, SEARCH = "question", "search"  # somebody waits for the answer
NEW_PERSON, SCENE, STOCK = "new_person", "scene", "stock"  # the robot looks for itself
_FOR_A_PERSON = (QUESTION, SEARCH)

DEFAULTS: Dict[str, Any] = {
    "wait_for_model_s": 6.0,
    "quiet_after_talk_s": 4.0,
    "least_between_s": 5.0,
    "look_again_s": 60.0,
    "pause_max_s": 300.0,
}


class Dropped(Exception):
    """Somebody more important needs the model."""


class Turn:
    """The right to ask the model once."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        self.answered = False
        self.dropped = False
        self._hang_up: Optional[Callable[[], None]] = None
        self._lock = threading.Lock()

    def on_drop(self, hang_up: Callable[[], None]) -> None:
        """How to end the request that runs now."""
        with self._lock:
            self._hang_up = hang_up
            late = self.dropped
        if late:
            hang_up()

    def drop(self) -> None:
        with self._lock:
            self.dropped, hang_up = True, self._hang_up
        if hang_up is not None:
            hang_up()


class ModelGate:
    """``with gate.turn(reason) as turn`` gives a turn, or ``None`` when it is not the time to ask."""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.nobody_needs_it: Callable[[], bool] = lambda: True  # no talk, no following, not asleep
        self._changed = threading.Condition()
        self._running: Optional[Turn] = None
        self._people_waiting = 0
        self._quiet_until = 0.0
        self._last_look = float("-inf")
        self._failures = 0
        self._count: Dict[str, int] = {}

    def may_look(self, reason: str) -> bool:
        """Whether the robot may look for itself now; asking costs nothing."""
        if not self.nobody_needs_it():
            return False
        now = time.monotonic()
        with self._changed:
            if self._running is not None or self._people_waiting or now < self._quiet_until:
                return False
            return now - self._last_look >= self._pause(reason)

    def _pause(self, reason: str) -> float:
        shortest = float(self.cfg["least_between_s"])
        usual = shortest if reason == NEW_PERSON else float(self.cfg["look_again_s"])
        after_failures = min(float(self.cfg["pause_max_s"]), shortest * 2.0**self._failures) if self._failures else 0.0
        return max(usual, after_failures)

    def somebody_talks(self) -> None:
        """The model is needed for an answer in a moment."""
        with self._changed:
            self._quiet_until = time.monotonic() + float(self.cfg["quiet_after_talk_s"])
            self._drop_own_look()

    def _drop_own_look(self) -> None:
        if self._running is not None and self._running.reason not in _FOR_A_PERSON:
            self._running.drop()

    @contextmanager
    def turn(self, reason: str) -> Iterator[Optional[Turn]]:
        turn = self._wait_for_turn(reason) if reason in _FOR_A_PERSON else self._own_turn(reason)
        looked_before = self._last_look
        if turn is not None and reason not in _FOR_A_PERSON:
            self._last_look = time.monotonic()
        try:
            yield turn
        finally:
            if turn is not None:
                self._end(turn, looked_before)

    def _wait_for_turn(self, reason: str) -> Optional[Turn]:
        with self._changed:
            self._people_waiting += 1
            try:
                self._drop_own_look()
                if not self._changed.wait_for(lambda: self._running is None, float(self.cfg["wait_for_model_s"])):
                    return None
            finally:
                self._people_waiting -= 1
            return self._begin(reason)

    def _own_turn(self, reason: str) -> Optional[Turn]:
        may_look = self.may_look(reason)
        with self._changed:
            return self._begin(reason) if may_look and self._running is None else None

    def _begin(self, reason: str) -> Turn:
        self._running = Turn(reason)
        self._count[reason] = self._count.get(reason, 0) + 1
        return self._running

    def _end(self, turn: Turn, looked_before: float) -> None:
        with self._changed:
            if turn.answered:
                self._failures = 0
            elif turn.dropped:
                self._last_look = looked_before  # it has not seen anything
            else:
                self._failures += 1
            self._running = None
            self._changed.notify_all()

    def status(self) -> Dict[str, Any]:
        now = time.monotonic()
        with self._changed:
            return {
                "running": self._running.reason if self._running else "",
                "asked": dict(self._count),
                "failures": self._failures,
                "quiet_for_s": round(max(0.0, self._quiet_until - now), 1),
                "looked_ago_s": round(now - self._last_look, 1) if self._last_look > float("-inf") else None,
            }


__all__ = ["Dropped", "ModelGate", "NEW_PERSON", "QUESTION", "SCENE", "SEARCH", "STOCK", "Turn"]
