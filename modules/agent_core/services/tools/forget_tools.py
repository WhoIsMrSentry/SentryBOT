"""Forgetting on request. Asks when it is not clear what is meant, and says exactly what is gone."""
from __future__ import annotations

from typing import Any, List, Optional

from modules.agent_core.services.forgetting import DONE, Erased, Forgetting, content, listed

from .social_tools import _get_world_rag


def _shared_stores() -> List[Any]:
    """Where the camera, the brain and the talks keep things; a part that is not there is left out."""
    from modules.cognitive_memory import get_default as social
    from modules.cognitive_memory.services.chat_rag import get_default as talks

    return [store for store in (_get_world_rag(), talks(), social()) if store is not None]


class ForgetToolsMixin:
    memory: Any
    also_forgets: List[Any]  # what else keeps words, besides the memories
    weather: Any  # knows where the person lives
    erased: Optional[Erased] = None  # by the last forgetting

    def forget_fact(self, about: str, which: str = "") -> str:
        subject = content(about)
        if not subject and not which:
            return "Nothing was deleted: failed, it is not clear what is meant. One subject at a time; not everything at once."
        places = (self.memory, *_shared_stores(), self.weather, *self.also_forgets)
        forgetting = Forgetting([place for place in places if place is not None])
        fitting = forgetting.about(subject)
        chosen = forgetting.choose(which, fitting) if which else fitting
        if len(chosen) > 1 and not which or which and not chosen:
            if not fitting:
                return f"Nothing was deleted: failed, no note fits {which!r}."
            return (
                "Nothing was deleted yet: failed, several notes fit. Name them to the person and ask which one is meant; then "
                f"call forget_fact again with its id in `which`, or with which='all' for all of these:\n{listed(fitting)}"
            )
        erased = self.erased = forgetting.erase(chosen, subject)
        if not erased.count:
            return f"Nothing about {about!r} is in the memory, so nothing was deleted."
        what = "; ".join(f'"{note.text}"' for note in chosen) or f"old talks about {about!r}"
        partly = f" But it failed in {', '.join(erased.broken)}; tell the person." if erased.broken else ""
        still = f"\nStill known (ask before you delete it, by its id):\n{listed(erased.left)}" if erased.left else ""
        return f"{DONE}: {what} ({erased.count} entries deleted).{partly}{still}{_known_face(about)}"


def _known_face(name: str) -> str:
    from modules.cognitive_memory import get_default

    db = get_default()
    if db is None or not db.persons.get_by_name(str(name or "").strip()):
        return ""
    return f"\nThe name and the face of {name} are still known; you cannot delete those."


__all__ = ["ForgetToolsMixin"]
