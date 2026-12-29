"""The agent's side of reminders; the scheduler keeps them and says them when it is time."""
from __future__ import annotations

from typing import Any, Dict, List

from modules.agent_core.services.spoken_time import read as read_time

from .watch_tools import WatchToolsMixin

_ROUTE = "scheduler/reminders"


def _line(one: Dict[str, Any]) -> str:
    left = float(one.get("in_minutes") or 0.0)
    ahead = (
        f"{left * 60:.0f} seconds" if left < 1 else f"{round(left, 1):g} min" if left < 90
        else f"{left / 60:.1f} h" if left < 2880 else f"{left / 1440:.0f} days"
    )
    often = "every day, next " if one.get("every_day") else ""
    return f"[{one['id']}] {one.get('text') or 'timer'}: {often}{one['when']} (in {ahead})"


def _lines(items: Any) -> str:
    return "; ".join(map(_line, items or []))


class ReminderToolsMixin(WatchToolsMixin):
    """Reminders, alarms and timers for ToolRegistry."""

    def set_reminder(
        self, text: str = "", in_minutes: float = 0.0, in_seconds: float = 0.0, at: str = "", day: str = "",
        every_day: bool = False,
    ) -> str:
        language = self.localize_speech_fn("", "")[1] if callable(self.localize_speech_fn) else ""
        understood = read_time(self.heard)
        heard = understood.arguments if understood else {}
        wanted = {"text": text or heard.get("text", ""), "at": at, "day": day, "every_day": every_day, "language": language}
        if not (at or in_minutes or in_seconds):  # a small model forgets the time that was said, or what it is for
            wanted.update({name: value for name, value in heard.items() if name != "text"})
            in_minutes = heard.get("in_minutes", 0.0)
        try:
            wanted["in_minutes"] = float(in_minutes or 0) + float(in_seconds or 0) / 60
            reply = self._http.post(_ROUTE, json_data=wanted).json()
        except Exception as exc:
            return f"The reminder was not set: failed, {exc}"
        if not reply.get("ok"):
            return f"The reminder was not set: failed, {reply.get('error') or reply.get('detail')}"
        return f"Set: {_line(reply['reminder'])}. Tell the person this day and time."

    def known_reminders(self) -> List[Dict[str, Any]]:
        return self._http.get(_ROUTE).json().get("reminders") or []

    def list_reminders(self) -> str:
        try:
            known = self.known_reminders()
        except Exception as exc:
            return f"The reminders cannot be read: failed, {exc}"
        timed = f"Set are: {_lines(known)}." if known else "No reminder, alarm or timer is set."
        return f"{timed} {self.watches_told()}".strip()

    def cancel_reminder(self, which: str = "") -> str:
        try:
            reply = self._http.delete(_ROUTE, params={"which": which}).json()
        except Exception as exc:
            return f"Nothing was cancelled: failed, {exc}"
        if reply.get("cancelled"):
            return f"Cancelled: {_lines(reply['cancelled'])}"
        known = _lines(reply.get("reminders"))
        return f"Nothing was cancelled ({reply.get('error')}). Ask which one is meant: {known}" if known else "There was nothing to cancel."


__all__ = ["ReminderToolsMixin"]
