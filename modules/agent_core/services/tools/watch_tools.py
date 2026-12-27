"""The agent's side of standing tasks ("tell me when somebody comes", "turn on the lights when I come"); the scheduler keeps
them, looks and does them."""
from __future__ import annotations

import re
from typing import Any, Dict, List

from modules.agent_core.services.basic_commands import BasicCommands
from modules.agent_core.services.spoken_watch import read as read_watch
from modules.agent_core.services.tool_picker import fold

_ROUTE = "scheduler/watches"
_WHO_CAME = re.compile(r"\b(?:geldi|gelen|ugradi|ugrayan|came|come by|been here)\b")
_WHAT = {
    "comes": "{who} comes", "leaves": "{who} leaves", "thing_seen": "you see this: {who}",
    "battery_low": "your battery falls to {percent:.0f}%",
}


def described(one: Dict[str, Any]) -> str:
    """A standing task in words for the model."""
    say = f', and do then: "{one["do"]}"' if one.get("do") else ""
    say += f', and say then: "{one["say"]}"' if one.get("say") else ""
    asked = f" (asked by {one['by']})" if one.get("by") else ""
    return f"[{one['id']}] {'every time' if one.get('every_time') else 'when'} {_WHAT[one['event']].format(**one)}{asked}{say}"


def told_to_the_model(watches: List[Dict[str, Any]], happened: List[Dict[str, str]]) -> List[str]:
    """The lines of the world state: what the robot watches for, and what of it has happened lately."""
    waiting, news = "; ".join(map(described, watches)), "; ".join(map(_happened, happened[-3:]))
    return [line for known, line in (
        (waiting, f"What you watch for now, the answer to 'neleri takip ediyorsun' and 'neyi bekliyorsun': {waiting}."),
        (news, f"What you noticed by yourself, and said or did: {news}"),
    ) if known]


def _happened(one: Dict[str, str]) -> str:
    done = f" You did: {one['did']}." if one.get("did") else f" You could not do: {one['could_not']}." if one.get("could_not") else ""
    return f"{one['at']} {one['what']}{done}"


class WatchToolsMixin:
    """Standing tasks for ToolRegistry."""

    _http: Any
    world_state: Any
    localize_speech_fn: Any = None
    heard: str = ""  # the sentence that is being answered

    def tell_when(
        self, event: str = "", who: str = "", say: str = "", do: str = "", every_time: bool = False, until: str = "",
        percent: float = 0.0,
    ) -> str:
        said = read_watch(self.heard, BasicCommands(self).can_wait) or {}
        event = event or said.get("event", "")
        if said.get("event") == event:  # a small model puts the name of the speaker or a sentence without the name here
            who = said.get("who", who) if not who or said.get("who") in ("anyone", "stranger") else who
            say, do = (say or said["say"]) if said.get("say") else "", said.get("do", "")
            every_time = "every_time" in said  # the model likes to add it although nobody said "her seferinde"
        wanted = {
            "event": event, "who": who, "say": say, "do": do, "tell": bool(said.get("tell")), "every_time": bool(every_time), "until": until,
            "percent": float(percent or said.get("percent") or 0), "by": self._who_asks(),
            "language": self.localize_speech_fn("", "")[1] if callable(self.localize_speech_fn) else "",
        }
        try:
            reply = self._http.post(_ROUTE, json_data=wanted).json()
        except Exception as exc:
            return f"This was not set: failed, {exc}"
        if not reply.get("ok"):
            return f"This was not set: failed, {reply.get('error') or reply.get('detail')}"
        hint = f" But {reply['hint']}. The person has to hear this from you now." if reply.get("hint") else ""
        then = "do it" if reply["watch"].get("do") else "say it aloud"
        return f"Set: you {then} {described(reply['watch'])}. It has not happened yet. Promise it in one short sentence.{hint}"

    def _who_asks(self) -> str:
        state = getattr(getattr(self, "world_state", None), "get_state", dict)()
        return str(state.get("speaker") or "")

    def known_watches(self) -> List[Dict[str, Any]]:
        return self._http.get(_ROUTE).json().get("watches") or []

    def watches_told(self) -> str:
        """What the robot watches for and what has happened, for the list of reminders."""
        try:
            reply = self._http.get(_ROUTE).json()
        except Exception as exc:
            return f"What you watch for cannot be read: failed, {exc}"
        watches, happened = reply.get("watches") or [], reply.get("happened") or []
        told = " ".join(told_to_the_model(watches, happened))
        if happened or not _WHO_CAME.search(fold(self.heard)):
            return told
        if watches:
            return f"{told} Nothing of this has happened so far."
        return "Who came is not known: failed, nobody had asked you to watch. Say that you do not know it, because you did not watch."

    def stop_telling(self, which: str = "") -> str:
        try:
            reply = self._http.delete(_ROUTE, params={"which": which}).json()
        except Exception as exc:
            return f"Nothing was cancelled: failed, {exc}"
        if reply.get("cancelled"):
            return f"Cancelled, you do not tell it any more: {'; '.join(map(described, reply['cancelled']))}"
        known = "; ".join(map(described, reply.get("watches") or []))
        return f"Nothing was cancelled ({reply.get('error')}). Ask which one is meant: {known}" if known else "There was nothing to cancel."


__all__ = ["WatchToolsMixin", "described", "told_to_the_model"]
