"""The agent's side of "where is my key?": the camera looks, and three memories say what they know."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List

from modules.cognitive_memory.services.text_utils import shared_words

from .social_tools import _get_world_rag as get_world_memory

logger = logging.getLogger("agent.tools.find")

_TOLD = {"agent_tool", "dialogue_consolidator"}  # facts from a person; plain sentences it heard are stored as well
_STEPS = ((86400, "day"), (3600, "hour"), (60, "minute"))
_SIDES = {"left": "to my left", "right": "to my right", "ahead": "straight ahead of me"}


def _ago(seconds: float) -> str:
    for length, unit in _STEPS:
        count = int(seconds // length)
        if count:
            return f"{count} {unit}{'s' if count > 1 else ''} ago"
    return "a moment ago"


def _where(thing: Dict[str, Any]) -> str:
    near = [str(name) for name in thing.get("near") or []]
    parts = [str(thing.get("place") or ""), f"beside: {', '.join(near)}" if near else "", _SIDES.get(thing.get("side"), "")]
    return f"{thing.get('name')} ({'; '.join(part for part in parts if part) or 'place not noted'})"


def _listed(things: List[Dict[str, Any]]) -> str:
    return "; ".join(f"{_where(thing)}, {_ago(float(thing.get('ago_s') or 0))}" for thing in things)


def _told_about(name: str) -> List[str]:
    """What a person told the robot about the thing, "the spare key is in the drawer"."""
    memory = get_world_memory()
    if memory is None:
        return []
    kind_of_thing = name.split()[-1]
    items = (memory.recall(name, limit=30) or {}).get("items") or []
    items = sorted(items, key=lambda item: -float(item.get("last_seen") or 0))  # things move: the newest word counts
    return [
        f"{item['summary']} ({_ago(time.time() - float(item.get('last_seen') or 0))})"
        for item in items
        if item.get("source") in _TOLD and shared_words(kind_of_thing, f"{item.get('name', '')} {item['summary']}")
    ][:3]


class FindToolsMixin:
    """Finding things for ToolRegistry."""

    _http: Any
    vlm_ask_timeout_s: float
    _is_searching = False

    def find_object(self, name: str) -> str:
        """Look for a thing and tell where it is, or where and when it was seen last."""
        name = " ".join(str(name or "").split())
        if not name:
            return "Error: say which thing to look for."
        result = self._search(name)
        thing = result.get("thing")
        if result.get("found") and thing:
            return f"I see it now: {_where(thing)}. My head is turned to it."
        lines = [self._not_seen(name, result)]
        if result.get("remembered"):
            lines.append(f"Seen earlier, it may have been moved since: {_listed(result['remembered'])}.")
        else:
            lines.append(f"I have never seen {name} before.")
            if result.get("others"):
                lines.append(f"[For you alone] Unless one of these is another word for {name}, do not mention them: {_listed(result['others'])}.")
        told = _told_about(name)
        if told:
            lines.append(f"A person told me: {' '.join(told)}")
        return " ".join(lines)

    @staticmethod
    def _not_seen(name: str, result: Dict[str, Any]) -> str:
        if not result.get("ok"):
            why = {"dark": "it is too dark", "busy": "I am still searching for something else", "no_answer": "the camera model does not answer"}
            return f"I cannot look right now ({why.get(result.get('reason'), 'no picture')})."
        looked = int(result.get("looked") or 1)
        return f"I do not see {name} {'around me' if looked > 1 else 'in front of me'} now."

    def _search(self, name: str) -> Dict[str, Any]:
        self._is_searching = True
        try:
            reply = self._http.post("vlm/things/find", json_data={"name": name}, timeout=float(self.vlm_ask_timeout_s))
            return reply.json() if reply.status_code == 200 else {}
        except Exception as exc:
            logger.warning("search for a thing failed: %s", exc)
            return {}
        finally:
            self._is_searching = False

    def stop_searching(self) -> None:
        """The person said something else in the meantime."""
        if not self._is_searching:
            return
        try:
            self._http.post("vlm/things/stop", timeout=1.0)
        except Exception as exc:
            logger.debug("search could not be stopped: %s", exc)
