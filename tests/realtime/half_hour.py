"""Lets a real brain live through half an hour in seconds and writes down everything it does by itself."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, NamedTuple, Optional

import pytest

_BODY = {("animate", "/run"), ("piservo", "/gesture"), ("arduino", "/request"), ("vlm", "/follow/start")}


class Deed(NamedTuple):
    at: float  # seconds since the start
    kind: str  # "say", "llm" (the language model was asked to act), "answer" or "move"
    what: str


class Life:
    """A clock that only moves when told to, and a diary of what the brain sends out."""

    def __init__(self, brain: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self.brain, self.diary = brain, []  # type: Any, List[Deed]
        self.people: List[Dict[str, Any]] = []
        self.scene: Dict[str, Any] = {"summary": "bos bir oda", "importance_score": 0.3}
        self.line = 0
        self.asked = False
        self._start = self._now = time.time()
        self._strangers = {thread.ident for thread in threading.enumerate()} - {threading.get_ident()}
        for name, ours in (("time", lambda: self._now), ("monotonic", lambda: self._now), ("sleep", self._pass_time)):
            monkeypatch.setattr(time, name, self._only_here(ours, getattr(time, name)))
        monkeypatch.setattr(brain.client, "_post", self._post)
        monkeypatch.setattr(brain.client, "_get", self._get)
        monkeypatch.setattr(brain, "agent", _Agent(self))
        brain.mood.last_update = self._now  # built before the clock was ours
        brain.state["last_interaction"] = self._now

    # -- clock ----------------------------------------------------------------
    @property
    def seconds(self) -> float:
        return self._now - self._start

    def _only_here(self, ours: Callable[..., Any], real: Callable[..., Any]) -> Callable[..., Any]:
        """Threads other tests left running keep the real clock: their naps made hours of the half hour."""
        return lambda *args: (real if threading.get_ident() in self._strangers else ours)(*args)

    def _pass_time(self, seconds: float) -> None:
        self._now += max(0.0, float(seconds))

    def live(self, minutes: float, each_second: Optional[Callable[[], None]] = None) -> None:
        end = self._now + minutes * 60.0
        while self._now < end:
            if each_second is not None:
                each_second()
            self.brain._sense_vision()
            self.brain._think()
            self._now += 1.0

    def tell(self, text: str) -> None:
        """Somebody says something to the robot."""
        self.asked = True
        try:
            self.brain.hear(text, "tr", ts=self._now)
        finally:
            self.asked = False

    # -- what the robot does ----------------------------------------------------
    def write(self, kind: str, what: str) -> None:
        self.diary.append(Deed(round(self.seconds, 1), "answer" if self.asked else kind, what))

    def did(self, *kinds: str, since: float = 0.0) -> List[Deed]:
        return [d for d in self.diary if d.kind in kinds and d.at >= since]

    def _post(self, service: str, endpoint: str, json: Any = None, params: Any = None, **_: Any) -> Any:
        body = json if isinstance(json, dict) else {}
        payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}
        if (service, endpoint) == ("agent_core", "/actions/queue"):
            if body.get("type") == "speak":
                self.write("say", str(payload.get("text")))
            elif body.get("type") == "head_move":
                self.write("move", "head")
        elif (service, endpoint) == ("agent_core", "/events"):
            if not payload.get("silent"):  # the agent reads such an event out loud
                self.write("say", f"bildirim {body.get('type')}")
        elif service == "speak" and "text" in body:
            self.write("say", str(body.get("text")))
        elif service == "ollama":
            return {"ok": True, "answer": self._thought(str((params or {}).get("query")))}
        elif (service, endpoint) in _BODY:
            name = (params or {}).get("name") or body.get("cmd") or endpoint
            if name != "liveliness":  # breathing is not a decision
                self.write("move", f"{service}:{name}")
        return {"ok": True}

    def _thought(self, prompt: str) -> str:
        """The language model: the same greeting for the same person, something new for everything else."""
        if "ritual_" in prompt or "selamlama" in prompt:
            return "Selam Ada" if "Ada" in prompt else "Selam Emir"
        self.line += 1
        return f"Aklima gelen soz {self.line}"

    # -- what the robot perceives -------------------------------------------------
    def _get(self, service: str, endpoint: str, params: Any = None, **_: Any) -> Any:
        if service == "state_manager":
            return {"operational": "active"}
        if endpoint == "/results/latest":
            return {"results": [dict(p) for p in self.people]}
        if endpoint == "/context/latest":
            return {"available": True, "context": {**self.scene, "people": [dict(p) for p in self.people]}}
        if endpoint == "/memory/person":
            known = next((p for p in self.people if p["name"] == (params or {}).get("person")), None)
            return {"record": {"relationship": known["relationship"]}} if known else None
        return {"ok": True}


class _Agent:
    """Stands in for the language model: it always obliges, as the real one does."""

    is_busy = False

    def __init__(self, life: Life) -> None:
        self._life = life
        self.own_words: List[str] = []
        self.speech_arbiter = type("Quiet", (), {
            "is_speaking": staticmethod(lambda: False), "interrupt_all": staticmethod(lambda: None)})()

    def step_event(self, event_type: str, _prompt: str, **_: Any) -> Dict[str, Any]:
        self._life.write("llm", event_type)
        return {"text": ""}

    def step(self, _prompt: str, **_: Any) -> Dict[str, Any]:
        self._life.write("llm", "own_idea")
        return {"text": "Tamam", "speech_handled": True}

    def remember_own_words(self, text: str) -> None:
        self.own_words.append(text)

    def stop(self) -> None:
        return


def person(name: str, relationship: str, level: int, **more: Any) -> Dict[str, Any]:
    return {"name": name, "label": "person", "relationship": relationship, "recognition_level": level,
            "confidence": 0.9, "distance_m": 1.5, **more}


__all__ = ["Deed", "Life", "person"]
