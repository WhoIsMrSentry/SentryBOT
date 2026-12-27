"""The one place where the robot decides what to do unasked.

Every part of the brain that wants something (greet, look, remark, warn, rest) hands in a Wish. The
centre scores all wishes together and picks at most one:

    score = base + need + novelty - repetition - disturbance + what people's reactions taught it

A living being does not do the very same thing twice in a row, does not talk to an empty room and does not
interrupt. Those rules, and which wishes may break them, live here and nowhere else.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import logging
import threading
from typing import Any, Callable, Deque, Dict, Iterable, List, NamedTuple, Optional, Tuple

logger = logging.getLogger("autonomy.decisions")

_HOUR_S = 3600.0


@dataclass(frozen=True)
class Wish:
    """Something the robot would like to do now. `kind` is a row of `decision_center.kinds`."""

    kind: str
    act: Callable[[], Any]  # returns True when the robot said something
    topic: str = ""         # what it is about: the same kind and topic is the same deed
    need: float = 0.0       # 0..1, how much the robot wants it
    novelty: float = 0.0    # 0..1, how new the reason is
    lane: str = "body"      # the background lane that carries it out

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.topic}"


@dataclass(frozen=True)
class Situation:
    """What decides whether a wish fits the moment."""

    somebody_here: bool = False
    talking: bool = False      # a person talks, or the robot is answering
    quiet: bool = False        # quiet hours, or somebody asked for silence
    last_talk_at: float = 0.0  # end of the last conversation


class Done(NamedTuple):
    at: float
    kind: str
    topic: str
    spoke: bool

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.topic}"


class DecisionCenter:
    def __init__(self, cfg: Optional[Dict[str, Any]] = None, learned: Callable[[str], float] = lambda _kind: 0.0) -> None:
        self.cfg = cfg if isinstance(cfg, dict) else {}
        self.learned = learned
        self._kinds: Dict[str, Dict[str, Any]] = dict(self.cfg.get("kinds") or {})
        weights = self.cfg.get("weights") or {}
        self._need_w = float(weights.get("need", 0.5))
        self._novelty_w = float(weights.get("novelty", 0.4))
        self._repetition_w = float(weights.get("repetition", 0.5))
        self._disturbance_w = float(weights.get("disturbance", 0.2))
        self._lock = threading.RLock()
        self._inbox: Dict[str, Tuple[Wish, float]] = {}
        self._done: Deque[Done] = deque(maxlen=200)
        self._running: Optional[Wish] = None
        self._running_since = 0.0
        self._last_scores: List[Dict[str, Any]] = []

    # -- wishes ------------------------------------------------------------------
    def offer(self, wish: Wish, now: float) -> None:
        """An event raised a wish: keep it until it is fulfilled or no longer makes sense."""
        with self._lock:
            self._inbox[wish.key] = (wish, now + float(self._rule(wish.kind).get("wait_s", 10.0)))

    def decide(self, wishes: Iterable[Wish], situation: Situation, now: float) -> Optional[Wish]:
        """The best wish that fits the moment, marked as running; None when doing nothing is best."""
        with self._lock:
            self._inbox = {key: item for key, item in self._inbox.items() if item[1] >= now}
            pool = {wish.key: wish for wish in wishes}
            pool.update({key: wish for key, (wish, _until) in self._inbox.items()})
            judged = [(self._score(wish, now), self._objection(wish, situation, now), wish) for wish in pool.values()]
            judged.sort(key=lambda item: item[0], reverse=True)
            self._last_scores = [
                {"wish": wish.key, "score": round(score, 2), "why_not": why_not} for score, why_not, wish in judged[:8]
            ]
            chosen = next((wish for _score, why_not, wish in judged if not why_not), None)
            if chosen is None:
                return None
            self._inbox.pop(chosen.key, None)
            if not self._rule(chosen.kind).get("urgent"):
                self._running, self._running_since = chosen, now
            self._note(chosen, now)
        logger.info("Decided: %s", chosen.key)
        return chosen

    def grant(self, wish: Wish, now: float) -> bool:
        """For a reflex (`urgent`) that cannot wait for its turn: may it happen right now?"""
        with self._lock:
            if self._objection(wish, Situation(), now):
                return False
            self._note(wish, now)
            return True

    def _note(self, wish: Wish, now: float) -> None:
        self._done.append(Done(now, wish.kind, wish.topic, self.speaks(wish.kind)))

    def finished(self, wish: Wish, *, said: bool) -> None:
        """The deed is over. One that did not lead to a word does not count as talking."""
        with self._lock:
            if self._running is wish:
                self._running = None
            for i in range(len(self._done) - 1, -1, -1):
                if self._done[i].key == wish.key:
                    self._done[i] = self._done[i]._replace(spoke=said)
                    return

    def eases(self, kind: str) -> Dict[str, float]:
        """Which needs a deed of this kind satisfies, and by how much."""
        return dict(self._rule(kind).get("eases") or {})

    def speaks(self, kind: str) -> bool:
        return bool(self._rule(kind).get("speaks"))

    def repeat_after_s(self, kind: str) -> float:
        return float(self._rule(kind).get("repeat_after_s", 0.0))

    # -- judging -----------------------------------------------------------------
    def _rule(self, kind: str) -> Dict[str, Any]:
        rule = self._kinds.get(kind)
        return rule if isinstance(rule, dict) else {}

    def _score(self, wish: Wish, now: float) -> float:
        rule = self._rule(wish.kind)
        score = float(rule.get("base", 0.0)) + self._need_w * wish.need + self._novelty_w * wish.novelty
        score += self.learned(wish.kind) - self._repetition_w * self._habituation(wish.kind, now)
        if rule.get("speaks"):
            score -= self._disturbance_w * self._spoken_share(now)
        return score

    def _habituation(self, kind: str, now: float) -> float:
        """How tired the robot is of this kind of deed: each one counts and fades over `recover_s`."""
        recover_s = float(self._rule(kind).get("recover_s", 0.0))
        if recover_s <= 0.0:
            return 0.0
        return sum(max(0.0, 1.0 - (now - d.at) / recover_s) for d in self._done if d.kind == kind)

    def _spoken_share(self, now: float) -> float:
        budget = float(self.cfg.get("max_spoken_per_hour", 12))
        return sum(d.spoke and now - d.at < _HOUR_S for d in self._done) / budget if budget > 0 else 1.0

    def _objection(self, wish: Wish, situation: Situation, now: float) -> str:
        """Why this wish has to wait; empty when nothing speaks against it."""
        rule = self._rule(wish.kind)
        if not rule or not rule.get("enabled", True):
            return "off"
        last = next((d for d in reversed(self._done) if d.key == wish.key), None)
        if last is not None and now - last.at < self.repeat_after_s(wish.kind):
            return "just did it"
        if self._score(wish, now) < float(self.cfg.get("min_score", 0.35)):
            return "not worth it"
        if rule.get("urgent"):
            return ""
        return self._bad_moment(rule, situation, now) or ("" if rule.get("at_once") else self._too_soon(wish, rule, now))

    def _bad_moment(self, rule: Dict[str, Any], situation: Situation, now: float) -> str:
        if situation.talking:
            return "conversation"
        if not rule.get("at_once") and now - situation.last_talk_at < float(self.cfg.get("after_talk_s", 15.0)):
            return "conversation just ended"
        if rule.get("needs_company") and not situation.somebody_here:
            return "nobody here"
        if rule.get("speaks") and situation.quiet and not rule.get("silent_when_quiet"):
            return "quiet"
        return ""

    def _too_soon(self, wish: Wish, rule: Dict[str, Any], now: float) -> str:
        if self._running is not None:
            if now - self._running_since < float(self.cfg.get("deed_time_limit_s", 20.0)):
                return "busy"
            self._running = None  # its job was dropped on the way
        ordinary = [d for d in self._done if not self._rule(d.kind).get("urgent")]
        if ordinary and ordinary[-1].key == wish.key:
            return "twice in a row"
        if ordinary and now - ordinary[-1].at < float(self.cfg.get("min_gap_s", 5.0)):
            return "one thing at a time"
        if rule.get("speaks"):
            spoken = [d.at for d in self._done if d.spoke]
            if spoken and now - spoken[-1] < float(self.cfg.get("speech_gap_s", 60.0)):
                return "spoke a moment ago"
            if self._spoken_share(now) >= 1.0:
                return "talked enough"
        return ""

    # -- looking in ----------------------------------------------------------------
    def recent(self, limit: int = 10) -> List[Done]:
        with self._lock:
            return list(self._done)[-limit:]

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "running": self._running.key if self._running else "",
                "waiting": sorted(self._inbox),
                "recent": [{"at": round(d.at, 1), "deed": d.key, "spoke": d.spoke} for d in list(self._done)[-10:]],
                "scores": list(self._last_scores),
            }


__all__ = ["DecisionCenter", "Done", "Situation", "Wish"]
