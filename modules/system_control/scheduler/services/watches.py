"""Standing tasks: "tell me when somebody comes", "turn on the lights when I come". They wait on disk until it happens.

Each one is a job of the ``Scheduler`` (kind ``watch``) that looks again and again, so it survives a restart. What is to
be said goes to the reminders, which wait until nobody talks. What is to be done is done at once by ``Hands``: lights,
head, sounds, never the wheels. Nothing here needs the LLM.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

from modules.cognitive_memory.services.text_utils import _folded, shared_words
from modules.common.failure_log import note_failure
from modules.common.job_types import JobContext, JobHandler, get_job_registry

from .reminders import Reminders, free_id, meant_by, next_time

logger = logging.getLogger("scheduler.watches")

KIND = "watch"
EVENTS = ("comes", "leaves", "thing_seen", "battery_low")
ANYONE, STRANGER = "anyone", "stranger"
UNKNOWN = "Unknown"  # the name of somebody the camera does not know
_ANYONE = {"", "anyone", "anybody", "someone", "somebody", "everyone", "everybody", "biri", "birisi", "birileri", "herhangi", "kimse", "herkes"}
_ME = {"me", "i", "ben", "beni", "myself"}
_STRANGER = {"stranger", "unknown", "yabanci", "yabancilar", "tanimadigin", "tanimadigim"}
_WORDS = {"comes": "gelince gelirse gelen", "leaves": "gidince giderse", "thing_seen": "gorursen gorunce", "battery_low": "pil sarj batarya battery"}

Seen = Dict[str, Any]


@dataclass
class Senses:
    """What the tasks look at; the gateway connects it. None: that cannot be seen or measured now."""

    people: Callable[[], Optional[List[Seen]]] = lambda: None
    faces: Callable[[], List[str]] = list
    thing: Callable[[str], Optional[Seen]] = lambda _name: None
    battery: Callable[[], Optional[float]] = lambda: None


@dataclass
class Hands:
    """Does what a task asks for besides talking; the gateway connects it to the brain."""

    can: Callable[[str], bool] = lambda _order: False
    do: Callable[[str, str], Tuple[bool, str]] = lambda _order, _language: (False, "")  # it worked, and what is to be said


@dataclass
class Presence:
    """Who came and who left, judged from one look after the other. The first look only shows who is there already."""

    cfg: Dict[str, Any]
    tracks: Set[int] = field(default_factory=set)
    here_at: Dict[str, float] = field(default_factory=dict)  # name -> when they were seen last; "" is anybody at all
    crowd: Deque[Tuple[float, int]] = field(default_factory=deque)
    looked: bool = False

    def look(self, people: List[Seen], faces_known: bool, now: float) -> List[Seen]:
        """The people who have just come. Somebody who looked aside for a moment has not."""
        there = [one for one in people if self._is_there(one, faces_known)]
        while self.crowd and now - self.crowd[0][0] > self.cfg["away_s"]:
            self.crowd.popleft()
        more = len(there) > max((count for _, count in self.crowd), default=0)
        came = [
            {**one, "just_named": one["track_id"] in self.tracks} for one in there if self._is_new(one, more, now)
        ] if self.looked else []
        self.looked, self.tracks = True, {one["track_id"] for one in there}
        self.crowd.append((now, len(there)))
        self.here_at.update({name: now for one in there for name in ("", one["name"])})
        return came

    def _is_there(self, one: Seen, faces_known: bool) -> bool:
        watched_s = one["here_for_s"] - one["seen_ago_s"]
        return one["name"] != UNKNOWN or watched_s >= self.cfg["name_s" if faces_known else "steady_s"]

    def _is_new(self, one: Seen, more: bool, now: float) -> bool:
        if one["name"] != UNKNOWN:
            return now - self.here_at.get(one["name"], float("-inf")) > self.cfg["away_s"]
        return more and one["track_id"] not in self.tracks

    def left(self, name: str, now: float) -> bool:
        """True once for everybody who was there and has not been seen for long enough."""
        if now - self.here_at.get(name, float("inf")) <= self.cfg["gone_s"]:
            return False
        del self.here_at[name]
        return True


class Watches:
    """Sets, lists and cancels standing tasks, and looks whether something has happened."""

    def __init__(self, reminders: Reminders, cfg: Dict[str, Any]) -> None:
        self.reminders, self.scheduler, self.cfg = reminders, reminders.scheduler, cfg
        self.senses, self.hands = Senses(), Hands()
        self.happened: Deque[Dict[str, str]] = deque(maxlen=int(cfg["happened"]))
        self._presence: Dict[str, Presence] = {}
        self._looks = {"comes": self._comes, "leaves": self._leaves, "thing_seen": self._thing_seen, "battery_low": self._battery_low}

    # -- setting, listing, cancelling ----------------------------------------------------
    def set(
        self, event: str, who: str = "", say: str = "", *, do: str = "", tell: bool = False, every_time: bool = False,
        until: str = "", percent: float = 0.0, by: str = "", language: str = "",
    ) -> Dict[str, Any]:
        """Raises ``ValueError`` when it is not clear what to watch for or what to do. ``tell``: also say that it happened,
        when there is something to ``do``. The same task again replaces the first one."""
        if event not in EVENTS:
            raise ValueError(f"unknown event {event!r}: give one of {', '.join(EVENTS)}")
        if do and not self.hands.can(do):
            raise ValueError(f"you cannot do this by yourself later: {do}. You can only {self.cfg['can_do']}")
        now, by = time.time(), by or self._only_one_here()
        who = self._who(event, who, by)
        if event in ("comes", "leaves") and who not in (ANYONE, STRANGER) and not self._knows(who):
            raise ValueError(f"the robot does not know the face of {who}; {who} has to stand in front of the camera and say their name first")
        about = {
            "event": event, "who": who, "by": by, "since": now,
            "every_time": bool(every_time) and event != "thing_seen",  # it would be said again with every picture
            "until": next_time(datetime.now(), at=until).timestamp() if until else now + float(self.cfg["forget_after_days"]) * 86400,
            "percent": float(percent or 0) or float(self.cfg["battery_low_percent"]),
            "do": " ".join(str(do or "").split()), "tell": bool(tell or say or not do),
        }
        known = self.all()
        same = [one["id"] for one in known if _task(one) == _task(about)]
        if not same and len(known) >= int(self.cfg["most"]):
            raise ValueError(f"there are {self.cfg['most']} such tasks already; cancel one first")
        job = {
            "id": same[0] if same else free_id(self.scheduler, f"{KIND}_"), "kind": KIND, "text": " ".join(str(say or "").split()),
            "target": str(language or ""), "every_s": float(self.cfg["every_s"][event]), "json": about,
        }
        self._presence.pop(job["id"], None)
        return self._shown(self.scheduler.add_or_update_job(job, persist=True))

    @staticmethod
    def _who(event: str, who: str, by: str) -> str:
        who = " ".join(str(who or "").split())
        words = set(_folded(who))
        if event == "battery_low":
            return ""
        if event == "thing_seen":
            if not words:
                raise ValueError("which thing? give its name as `who`")
            return who
        if words and words <= _ME:
            if not by:
                raise ValueError("it is not known who is speaking; ask for the name")
            return by
        return STRANGER if words & _STRANGER else ANYONE if not words or words & _ANYONE else who

    def _knows(self, who: str) -> bool:
        return any(shared_words(who, name) for name in self.senses.faces())

    def _only_one_here(self) -> str:
        """Whoever asks is standing there, when nobody else is."""
        names = [one["name"] for one in self.senses.people() or []]
        return names[0] if len(names) == 1 and names[0] != UNKNOWN else ""

    def all(self) -> List[Dict[str, Any]]:
        return [self._shown(job) for job in self.scheduler.list_jobs() if job["kind"] == KIND]

    def cancel(self, which: str = "") -> List[Dict[str, Any]]:
        """Forget one; see ``meant_by``."""
        meant = meant_by(which, self.all(), lambda one: f"{one['who']} {one['say']} {one['do']} {_WORDS[one['event']]}")
        for one in meant:
            self._forget(one["id"])
        return meant

    def _forget(self, job_id: str) -> None:
        self._presence.pop(job_id, None)
        self.scheduler.remove_job(job_id)

    def hint(self, one: Dict[str, Any]) -> str:
        """What the person should know about this task now, so that nobody waits for nothing."""
        if one["event"] == "battery_low":
            return "" if self.senses.battery() is not None else "the battery level cannot be measured now, so nothing is said until it can"
        people = self.senses.people()
        if people is None:
            return "the camera is off, so nothing is noticed until it is on"
        if one["event"] == "thing_seen" or one["who"] in (ANYONE, STRANGER):
            return ""
        if one["event"] == "comes" and any(shared_words(one["who"], person["name"]) for person in people):
            return f"{one['who']} is here now; it is said when they come back"
        return ""

    @staticmethod
    def _shown(job: Dict[str, Any]) -> Dict[str, Any]:
        about = job["json"]
        return {
            "id": job["id"], "say": job["text"], "until": f"{datetime.fromtimestamp(about['until']):%Y-%m-%d %H:%M}",
            **{name: about[name] for name in ("event", "who", "by", "every_time", "percent")}, "do": about.get("do", ""),
        }

    # -- looking -------------------------------------------------------------------------
    def look(self, job: Dict[str, Any]) -> str:
        """One look of one task; gives what is said when it has happened."""
        about = job["json"]
        if time.time() > about["until"]:
            self._forget(job["id"])
            return ""
        found = self._looks[about["event"]](job["id"], about)
        if found is None:
            return ""
        if not about["every_time"]:
            self._forget(job["id"])  # before the deed: a robot that is switched off in the middle does not do it again
        did, answer = self._do(about.get("do", ""), job["target"])
        sentence = " ".join(filter(None, (
            (job["text"] or self._sentence(job, found)) if about.get("tell", True) or not did else "", answer,
        )))
        logger.info("Watch: %s%s", about["event"], f", said: {sentence}" if sentence else "")
        news = {"at": f"{datetime.now():%Y-%m-%d %H:%M}", "what": self._sentence(job, found, call=False)}
        if about.get("do"):
            news["did" if did else "could_not"] = about["do"]
        if news not in self.happened:  # two tasks may wait for the same person
            self.happened.append(news)
        if sentence:
            self.reminders.tell(sentence, job["target"])
        return sentence

    def _do(self, order: str, language: str) -> Tuple[bool, str]:
        if not order:
            return True, ""
        try:
            did, answer = self.hands.do(order, language or self.cfg["language"])
        except Exception as exc:
            note_failure("doing what a standing task asks for", exc, logger)
            did, answer = False, ""
        logger.info("Watch did %s: %s", order, "ok" if did else "it did not work")
        return did, answer if did else self._words(language)["could_not"].format(do=order)

    def _words(self, language: str) -> Dict[str, Any]:
        return self.cfg["say"].get(str(language)[:2]) or self.cfg["say"][self.cfg["language"]]

    def _sentence(self, job: Dict[str, Any], found: Dict[str, Any], call: bool = True) -> str:
        words, about = self._words(job["target"]), job["json"]
        who = found.get("who", about["who"])
        said = str((words[who] if who in (ANYONE, STRANGER) else words)[about["event"]]).format(call=about["by"] or words["call"], **{"who": who, "place": "", "percent": "", **found})
        return said if call else said.partition(", ")[2]

    def _present(self, job_id: str) -> Optional[Tuple[Presence, List[Seen], float]]:
        """None while the camera is off; afterwards the first look counts anew."""
        people = self.senses.people()
        if people is None:
            self._presence.pop(job_id, None)
            return None
        presence, now = self._presence.setdefault(job_id, Presence(self.cfg)), time.monotonic()
        return presence, presence.look(people, bool(self.senses.faces()), now), now

    def _comes(self, job_id: str, about: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        seen = self._present(job_id)
        for person in seen[1] if seen else []:
            name = person["name"]
            if about["who"] == STRANGER and name == UNKNOWN:
                return {}
            if about["who"] == ANYONE and not person["just_named"] and _key(name) != _key(about["by"]):
                return {"who": ANYONE if name == UNKNOWN else name}
            if about["who"] not in (ANYONE, STRANGER) and shared_words(about["who"], name):
                return {"who": name}
        return None

    def _leaves(self, job_id: str, about: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        seen = self._present(job_id)
        if seen is None:
            return None
        presence, _, now = seen
        if about["who"] in (ANYONE, STRANGER):
            return {} if presence.left("" if about["who"] == ANYONE else UNKNOWN, now) else None
        name = next((one for one in presence.here_at if one and shared_words(about["who"], one)), None)
        return {"who": name} if name and presence.left(name, now) else None

    def _thing_seen(self, _job_id: str, about: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        thing = self.senses.thing(about["who"])
        if thing is None or float(thing["seen_at"]) <= about["since"]:
            return None
        return {"place": f", {thing['place']}" if thing.get("place") else ""}

    def _battery_low(self, job_id: str, about: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        percent = self.senses.battery()
        if percent is None:
            return None
        presence = self._presence.setdefault(job_id, Presence(self.cfg))  # `looked`: it was said, and the battery is still low
        if percent > about["percent"] + float(self.cfg["battery_again_percent"]):
            presence.looked = False
        if percent > about["percent"] or presence.looked:
            return None
        presence.looked = True
        return {"percent": f"{percent:.0f}"}


def _key(name: str) -> str:
    return " ".join(_folded(name))


def _task(one: Dict[str, Any]) -> Tuple[str, ...]:
    return one["event"], _key(one["who"]), _key(one["do"])


class WatchHandler(JobHandler):
    kind = KIND

    async def execute(self, context: JobContext) -> Any:
        try:
            return {"said": await asyncio.to_thread(context.services["watches"].look, context.job.metadata["job_config"])}
        except Exception as exc:
            note_failure("a standing task", exc, logger)
            raise


def attach_watches(reminders: Reminders, cfg: Dict[str, Any]) -> Watches:
    """Teach the scheduler to watch; to be done before it starts."""
    if get_job_registry().get(KIND) is None:
        get_job_registry().register(WatchHandler)
    watches = Watches(reminders, cfg["watches"])
    reminders.scheduler.add_service("watches", watches)
    return watches


__all__ = ["ANYONE", "EVENTS", "Hands", "KIND", "STRANGER", "Senses", "Watches", "attach_watches"]
