"""What the robot asked of its board last. The board does not report its text display, lasers, fan and wheels, and
without a board these orders are the only thing there is to show."""
from __future__ import annotations

import textwrap
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

_HEAD = (("pan", ("pan", "head_pan")), ("tilt", ("tilt", "head_tilt")))
_LINES = ("l1", "l2", "l3", "l4")
_STOPS = frozenset({"estop", "home", "stand"})
_LCD_ROWS, _LCD_WIDTH, _LCD_STAYS_S = 4, 20, 15.0  # as LCD_H, LCD_W and MENU_PI_TEXT_MS of the firmware
_PLAIN = str.maketrans("çÇğĞıİöÖşŞüÜâîû", "cCgGiIoOsSuUaiu")


def _on_display(rows: List[str]) -> List[str]:
    """The rows as the display shows them: plain letters, centred, wrapped when one is too long."""
    plain = [row.translate(_PLAIN) for row in rows]
    if any(len(row) > _LCD_WIDTH for row in plain):
        plain = textwrap.wrap(" ".join(filter(None, plain)), _LCD_WIDTH)[:_LCD_ROWS]
    shown = [" " * ((_LCD_WIDTH - len(row)) // 2) + row if row else "" for row in plain]
    return shown + [""] * (_LCD_ROWS - len(shown))


class LastOrders:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._head: Dict[str, float] = {}
        self._drive, self._drive_until = (0.0, 0.0), 0.0
        self._lasers = [False, False]
        self._fan: Optional[str] = None  # "auto" or per cent; None: nobody asked, the board's own setting holds
        self._switches: Dict[str, Optional[bool]] = {"avoid": None, "liveliness": None}  # None: nobody said so far
        self._lcd: Optional[List[str]] = None
        self._lcd_until = 0.0

    def note(self, payload: Dict[str, Any], at: Optional[float] = None) -> None:
        cmd, now = payload.get("cmd"), time.time() if at is None else at
        with self._lock:
            if cmd == "track":
                self._head.update(self._angles(payload))
                if payload.get("drive") is not None:
                    self._roll(payload["drive"], 0, None, now)
            elif cmd == "set_servo" and payload.get("index") in (0, 1):
                self._head["pan" if payload["index"] == 0 else "tilt"] = float(payload.get("deg", 90))
            elif cmd == "set_pose" and len(payload.get("pose") or []) >= 2:
                self._head = {"pan": float(payload["pose"][0]), "tilt": float(payload["pose"][1])}
            elif cmd == "drive":
                self._roll(payload.get("value"), payload.get("turn"), payload.get("ttl_ms"), now)
            elif cmd == "laser":
                self._shine(payload)
            elif cmd == "fan":
                self._fan = "auto" if payload.get("auto") else str(payload.get("duty"))
            elif cmd in self._switches:
                self._switches[cmd] = bool(payload.get("enable"))
            elif cmd == "lcd":
                self._write(payload, now)
            elif cmd in _STOPS:
                self._drive = (0.0, 0.0)
                self._lasers = [False, False] if cmd == "estop" else self._lasers

    def learn(self, state: Any) -> None:
        """The board's state page knows one of the switches, also when it was changed in the menu of the robot."""
        if isinstance(state, dict) and isinstance(state.get("avoid_enable"), bool):
            with self._lock:
                self._switches["avoid"] = state["avoid_enable"]

    def now(self, at: Optional[float] = None) -> Dict[str, Any]:
        moment = time.time() if at is None else at
        with self._lock:
            drive, turn = self._drive if moment < self._drive_until else (0.0, 0.0)
            lcd = self._lcd if moment < self._lcd_until else None
            return {
                "pan": self._head.get("pan"), "tilt": self._head.get("tilt"), "drive": drive, "turn": turn,
                "lasers": list(self._lasers), "fan": self._fan, "lcd": list(lcd) if lcd else None,
                **self._switches,
            }

    @staticmethod
    def _angles(payload: Dict[str, Any]) -> Dict[str, float]:
        found: Dict[str, float] = {}
        for axis, names in _HEAD:
            value = next((payload[name] for name in names if payload.get(name) is not None), None)
            if value is not None:
                found[axis] = float(value)
        return found

    def _roll(self, value: Any, turn: Any, ttl_ms: Any, now: float) -> None:
        self._drive: Tuple[float, float] = (float(value or 0), float(turn or 0))
        self._drive_until = now + float(ttl_ms) / 1000.0 if ttl_ms else float("inf")

    def _shine(self, payload: Dict[str, Any]) -> None:
        if not payload.get("on"):
            self._lasers = [False, False]
        elif payload.get("both"):
            self._lasers = [True, True]
        elif payload.get("id") in (1, 2):
            self._lasers = [payload["id"] == 1, payload["id"] == 2]

    def _write(self, payload: Dict[str, Any], now: float) -> None:
        rows = [str(payload.get(name) or "") for name in _LINES]
        if not any(rows):
            rows = ["", str(payload.get("top") or payload.get("msg") or ""), str(payload.get("bottom") or ""), ""]
        # After a while, and when told to, the board shows its own menu again.
        self._lcd = _on_display(rows) if any(rows) and not payload.get("restore") else None
        self._lcd_until = now + _LCD_STAYS_S


__all__ = ["LastOrders"]
