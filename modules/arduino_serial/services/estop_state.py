"""What the robot board last said about its emergency stop.

Only the board knows: a button, the tilt sensor, a lost heartbeat or the remote control can stop the
robot, and it can be armed again at its own menu. Screens show this record, never their own guess.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("arduino_serial.estop")


def _said(msg: Dict[str, Any]) -> Optional[bool]:
    """True = stopped, False = armed, None = the message says nothing about it."""
    if isinstance(msg.get("estop"), bool):
        return msg["estop"]
    if msg.get("event") == "estop" or "estopped" in (msg.get("msg"), msg.get("err")):
        return True
    return False if msg.get("msg") == "estop_cleared" else None


class EstopState:
    """``value`` is True, False, or None while the board has not said anything yet."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._listeners: List[Callable[[bool], None]] = []
        self.value: Optional[bool] = None
        self.heard = False  # the board has answered something since the start

    def learn(self, msg: Any) -> None:
        said = _said(msg) if isinstance(msg, dict) else None
        self.heard = self.heard or (isinstance(msg, dict) and "ok" in msg)
        with self._lock:
            if said is None or said == self.value:
                return
            self.value = said
            listeners = list(self._listeners)
        for listener in listeners:
            self._tell(listener, said)

    def forget(self) -> None:
        """The board restarted or messages were lost: ask it again."""
        with self._lock:
            self.value = None

    def listen(self, listener: Callable[[bool], None]) -> None:
        with self._lock:
            self._listeners.append(listener)
            value = self.value
        if value is not None:
            self._tell(listener, value)

    @staticmethod
    def _tell(listener: Callable[[bool], None], value: bool) -> None:
        try:
            listener(value)
        except Exception as exc:
            logger.warning("emergency stop listener failed: %s", exc)
