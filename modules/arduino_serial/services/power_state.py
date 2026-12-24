"""What the robot board last said about its battery.

The board measures it and says it in four shapes: the answer to ``power_status``, the state page over Wi-Fi, the
telemetry line and the power events. Everybody else (brain, face, consoles) reads the one shape made here.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict, List, Optional

from ..command_validators import POWER_POLICY_STATES, POWER_SOURCES

logger = logging.getLogger("arduino_serial.power")

UNKNOWN: Dict[str, Any] = {"battery_percent": None, "power_source": None, "power_policy": None}


def power_summary(msg: Any) -> Optional[Dict[str, Any]]:
    """``battery_percent`` (None = not known), ``power_source`` and ``power_policy``; None: the message says nothing."""
    if not isinstance(msg, dict):
        return None
    if isinstance(msg.get("power"), dict):
        msg = msg["power"]
    source = msg.get("power_src", msg.get("src"))
    if source not in POWER_SOURCES or "soc" not in msg:
        return None
    level = msg["soc"] if msg.get("soc_valid", True) else None
    measured = source == "battery" and isinstance(level, (int, float))  # the board calls an adapter "100 %"
    policy = msg.get("power_policy", msg.get("policy"))
    return {
        "battery_percent": round(float(level)) if measured else None,
        "power_source": source,
        "power_policy": policy if policy in POWER_POLICY_STATES else None,
    }


class PowerState:
    """``value`` has the three keys of ``UNKNOWN``; listeners hear every change."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._listeners: List[Callable[[Dict[str, Any]], None]] = []
        self.value: Dict[str, Any] = dict(UNKNOWN)

    def learn(self, msg: Any) -> None:
        said = power_summary(msg)
        if said is None:
            return
        with self._lock:
            if said["power_policy"] is None:  # the telemetry line leaves it out
                said["power_policy"] = self.value["power_policy"]
            if said == self.value:
                return
            self.value = said
            listeners = list(self._listeners)
        for listener in listeners:
            self._tell(listener, said)

    def listen(self, listener: Callable[[Dict[str, Any]], None]) -> None:
        with self._lock:
            self._listeners.append(listener)
            value = self.value
        self._tell(listener, value)

    @staticmethod
    def _tell(listener: Callable[[Dict[str, Any]], None], value: Dict[str, Any]) -> None:
        try:
            listener(dict(value))
        except Exception as exc:
            logger.warning("battery listener failed: %s", exc)


__all__ = ["PowerState", "UNKNOWN", "power_summary"]
