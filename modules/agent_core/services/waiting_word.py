"""A short "let me think" when an answer takes long; silence for over a second feels like not being heard."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

logger = logging.getLogger("agent.waiting_word")

_LASTS_S = 1.2


class WaitingWord:
    """Calls `say` once after `after_s`, unless the answer began before; `take_back` drops a word still queued."""

    def __init__(self, say: Callable[[], Any], take_back: Callable[[], Any], after_s: float) -> None:
        self._say = say
        self._take_back = take_back
        self._lock = threading.Lock()
        self._answered = False
        self._said_at = float("-inf")
        self._timer = threading.Timer(max(0.0, after_s), self._speak)
        self._timer.daemon = True
        self._timer.start()

    def _speak(self) -> None:
        with self._lock:  # an answer that begins now waits until the word is queued, and can then remove it
            if self._answered:
                return
            self._said_at = time.monotonic()
            try:
                self._say()
            except Exception:
                logger.debug("waiting word not spoken", exc_info=True)

    @property
    def is_heard(self) -> bool:
        """It is being said now, so half a sentence after it would not be heard any sooner than a whole one."""
        return time.monotonic() - self._said_at < _LASTS_S

    def answered(self) -> None:
        with self._lock:
            if self._answered:
                return
            self._answered = True
        self._timer.cancel()
        self._take_back()


__all__ = ["WaitingWord"]
