"""Whose words count.

With `needs_wakeword` only the sentence that follows the wake word is meant for the robot. The wake word opens
the ears for a while; somebody who talks keeps them open until the sentence is over, and that sentence closes
them again. Everything else that is said in the room stays on the robot and is forgotten.
"""
from __future__ import annotations

from collections import deque
import logging
import threading
from typing import Callable, Deque, List, Optional, Tuple

logger = logging.getLogger("speech.ears")

_LONGEST_SENTENCE_S = 25.0  # a sentence that never ends must not keep the ears open for ever


class Ears:
    def __init__(self, needs_wakeword: bool = False, window_s: float = 12.0) -> None:
        self.needs_wakeword = bool(needs_wakeword)
        self.window_s = max(1.0, float(window_s))
        self._lock = threading.Lock()
        self._change = threading.RLock()  # one change at a time, listeners included, so that they hear them in order
        self._timer: Optional[threading.Timer] = None
        self._called = self._talking = self._late = False
        self._listeners: List[Callable[[bool, bool], None]] = []

    @property
    def longest_s(self) -> float:
        """The ears are certainly closed again after this time."""
        return self.window_s + _LONGEST_SENTENCE_S

    @property
    def called(self) -> bool:
        """The wake word was said, and its sentence has not come yet."""
        with self._lock:
            return self._called

    @property
    def open(self) -> bool:
        return self.called or not self.needs_wakeword

    def on_change(self, listener: Callable[[bool, bool], None]) -> None:
        """`listener(called, understood)`; `understood` tells whether the ears close because a sentence came."""
        self._listeners.append(listener)

    def call(self) -> None:
        """The wake word was said, perhaps once more: the time to begin a sentence starts anew."""
        with self._change:
            with self._lock:
                self._called, self._talking, self._late = True, False, False
                self._start_timer(self.window_s)
            logger.info("Listening for %.0f s", self.window_s)
            self._tell(True, False)

    def voice(self, started: bool) -> None:
        """Somebody began to talk, or it was nothing."""
        with self._lock:
            self._talking = self._called and started
            if self._talking or not (self._called and self._late):
                return
        self._close(understood=False)

    def understood(self) -> None:
        """The sentence is here."""
        self._close(understood=True)

    def _time_is_up(self) -> None:
        with self._change:
            with self._lock:
                if self._timer is not threading.current_thread():
                    return  # called once more in the meantime
                if self._talking and not self._late:
                    self._late = True
                    self._start_timer(_LONGEST_SENTENCE_S)
                    return
            self._close(understood=False)

    def _start_timer(self, seconds: float) -> None:
        self._stop_timer()
        self._timer = threading.Timer(seconds, self._time_is_up)
        self._timer.daemon = True
        self._timer.start()

    def _stop_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = None

    def _close(self, understood: bool) -> None:
        with self._change:
            with self._lock:
                self._stop_timer()
                if not self._called:
                    return
                self._called = self._talking = self._late = False
            logger.info("Listening ends (%s)", "sentence heard" if understood else "nothing was said")
            self._tell(False, understood)

    def _tell(self, called: bool, understood: bool) -> None:
        for listener in list(self._listeners):
            try:
                listener(called, understood)
            except Exception as exc:
                logger.warning("somebody was not told that the ears changed: %s", exc)


class LastSound:
    """The last moments of mono PCM16. The wake word is found up to half a second after it was said, and by then
    the first words of the command are over."""

    def __init__(self, seconds: float = 2.0) -> None:
        self._seconds = seconds
        self._chunks: Deque[Tuple[float, bytes]] = deque()

    def add(self, sound: bytes, heard_at: float) -> None:
        self._chunks.append((heard_at, sound))
        while self._chunks[0][0] < heard_at - self._seconds:
            self._chunks.popleft()

    def since(self, moment: float) -> List[bytes]:
        return [sound for heard_at, sound in self._chunks if heard_at > moment]


__all__ = ["Ears", "LastSound"]
