"""Reminders, alarms and timers: kept on disk, said when their time comes, then forgotten.

They are jobs of the ``Scheduler`` (kind ``reminder``), so they survive a restart. What came due while the
robot was off is said when it is back, with the time it was meant for. Nothing here needs the LLM.
``tell`` says anything else the same way, as soon as nobody talks (kind ``news``).
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from modules.cognitive_memory.services.text_utils import _folded, shared_words
from modules.common.job_types import JobContext, JobHandler, get_job_registry
from modules.common.time_utils import parse_hhmm

from .runner import Scheduler

logger = logging.getLogger("scheduler.reminders")

KIND, NEWS = "reminder", "news"
_PREFIX = f"{KIND}_"
Shown = Dict[str, Any]
_WEEKDAYS = {
    name: number
    for number, names in enumerate((
        "monday pazartesi", "tuesday sali", "wednesday carsamba", "thursday persembe", "friday cuma",
        "saturday cumartesi", "sunday pazar",
    ))
    for name in names.split()
}
_DAYS_AHEAD = {"today": 0, "bugun": 0, "tonight": 0, "tomorrow": 1, "yarin": 1}
_JUST_A_TIMER = {
    "timer", "alarm", "alarmi", "zamanlayici", "zamanlayicisi", "sure", "suresi", "vakit", "zaman", "bitti", "doldu", "calar", "is",
    "over", "up", "time", "reminder", "hatirlatici", "hatirlatma",
}  # words that only say "the time is over"
_ALL = {"all", "hepsi", "hepsini", "tumu", "tumunu", "everything"}


def next_time(now: datetime, *, in_minutes: float = 0.0, at: str = "", day: str = "") -> datetime:
    """The moment that is meant; raises ``ValueError`` with a reason the LLM can repeat."""
    if float(in_minutes or 0) > 0:
        return now + timedelta(minutes=float(in_minutes))
    clock = parse_hhmm(_as_clock(at))
    if clock is None:
        raise ValueError("a time is missing: give in_minutes, or at as HH:MM (24 hours)")
    moment = now.replace(hour=clock[0], minute=clock[1], second=0, microsecond=0)
    word = " ".join(_folded(day))
    if not word:
        return moment if moment > now else moment + timedelta(days=1)
    if word in _WEEKDAYS:
        moment += timedelta(days=(_WEEKDAYS[word] - now.weekday()) % 7)
        return moment if moment > now else moment + timedelta(days=7)
    if word in _DAYS_AHEAD:
        moment += timedelta(days=_DAYS_AHEAD[word])
    else:
        moment = datetime.combine(_as_date(day), moment.time())
    if moment <= now:
        raise ValueError(f"{moment:%Y-%m-%d %H:%M} is over already, it is {now:%Y-%m-%d %H:%M} now")
    return moment


def _as_clock(at: str) -> str:
    text = str(at or "").strip().replace(".", ":")
    return f"{text}:00" if text.isdigit() else text


def _as_date(day: str):
    try:
        return datetime.strptime(str(day).strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"unknown day {day!r}: give today, tomorrow, a weekday or YYYY-MM-DD") from None


def meant_by(which: str, known: List[Shown], words: Callable[[Shown], str]) -> List[Shown]:
    """By its id or by words of it; without a word the only one there is. "all" means every one.
    Raises ``LookupError`` when it is not clear which one is meant."""
    if _ALL & set(_folded(which)):
        return known
    wanted = str(which or "").strip()
    by_id = [one for one in known if one["id"] == wanted.lower()]
    if by_id or not known:
        return by_id
    fits = {one["id"]: shared_words(wanted, words(one)) for one in known} if wanted else {}
    best = max(fits.values(), default=0)
    found = [one for one in known if fits.get(one["id"]) == best] if best else (known if not wanted else [])
    if len(found) != 1:
        raise LookupError("none fits" if not found else "several fit")
    return found


def free_id(scheduler: Scheduler, prefix: str) -> str:
    taken = {job["id"] for job in scheduler.list_jobs()}
    return next(name for name in (f"{prefix}{n}" for n in range(1, len(taken) + 2)) if name not in taken)


class Reminders:
    """Sets, lists and cancels reminders, and says the ones that are due."""

    def __init__(self, scheduler: Scheduler, cfg: Dict[str, Any], services: Optional[Dict[str, Any]] = None) -> None:
        self.scheduler = scheduler
        self.cfg = cfg
        self._services = services or {}
        self.remember: Optional[Callable[[str], None]] = None  # the brain's memory of what the robot said by itself
        self.answer: Optional[Callable[[str, str], str]] = None  # text and language -> the weather, the time..., or ""

    def set(
        self, text: str = "", *, in_minutes: float = 0.0, at: str = "", day: str = "", every_day: bool = False,
        language: str = "",
    ) -> Dict[str, Any]:
        """Raises ``ValueError`` when the time is not clear. The same thing at the same minute is kept once."""
        text = " ".join(str(text or "").split())
        text = "" if set(_folded(text)) <= _JUST_A_TIMER else text
        if len(self._jobs()) >= int(self.cfg["most"]):
            raise ValueError(f"there are {self.cfg['most']} reminders already; cancel one first")
        moment = next_time(datetime.now(), in_minutes=in_minutes, at=at, day="" if every_day else day)
        when = (
            {"at": f"{moment:%H:%M}", "max_retries": int(self.cfg["daily_tries"])} if every_day
            else {"run_at": moment.timestamp()}
        )
        same = [one for one in self.all() if (one["text"], one["when"], one["every_day"]) == (text, f"{moment:%Y-%m-%d %H:%M}", every_day)]
        if same:
            return same[0]
        job = self.scheduler.add_or_update_job(
            {
                "id": free_id(self.scheduler, _PREFIX), "kind": KIND, "text": text, "target": str(language or ""),
                "retry_delay_s": self.cfg["retry_delay_s"], **when,
            },
            persist=True,
        )
        return self._shown(job)

    def all(self) -> List[Dict[str, Any]]:
        return sorted(map(self._shown, self._jobs()), key=lambda shown: shown["when"])

    def cancel(self, which: str = "") -> List[Dict[str, Any]]:
        """Forget one; see ``meant_by``."""
        meant = meant_by(which, self.all(), lambda one: f"{one['text']} {one['when']}")
        for one in meant:
            self.scheduler.remove_job(_PREFIX + one["id"])
        return meant

    def tell(self, sentence: str, language: str = "") -> None:
        """Say this as soon as nobody talks."""
        job = {"id": free_id(self.scheduler, f"{NEWS}_"), "kind": NEWS, "text": sentence, "target": language}
        self.scheduler.add_or_update_job({**job, "retry_delay_s": self.cfg["retry_delay_s"], "run_at": time.time()}, persist=True)

    async def ring(self, job: Dict[str, Any]) -> Dict[str, Any]:
        """Say it. Raises when it could not be said, then the scheduler tries again a little later."""
        speak = self._services.get("speak")
        if speak is None:
            raise RuntimeError("the robot has no voice")
        if getattr(speak, "is_speaking", False) is True or getattr(getattr(speak, "player", None), "is_quiet", False) is True:
            raise RuntimeError("somebody is talking")
        await asyncio.to_thread(self._draw_attention)
        sentence = await asyncio.to_thread(self.sentence, job)
        language = {"language": job["target"]} if job.get("target") else {}
        said = await asyncio.to_thread(speak.speak, sentence, **language)
        if said.get("skipped") or not said.get("ok", True):
            raise RuntimeError(f"it was not said: {said.get('error') or 'somebody began to talk'}")
        logger.info("%s said: %s", str(job.get("kind") or KIND).capitalize(), sentence)
        if self.remember is not None:
            self.remember(sentence)
        return {"said": sentence}

    def sentence(self, job: Dict[str, Any], now: Optional[float] = None) -> str:
        words = self.cfg["say"].get(str(job.get("target") or "")[:2]) or self.cfg["say"][self.cfg["language"]]
        due = float(job.get("run_at") or 0.0)
        late = due and (time.time() if now is None else now) - due > float(self.cfg["late_after_s"])
        text, answer = str(job.get("text") or ""), self._answer(job)
        kind = NEWS if answer or job.get("kind") == NEWS else "reminder" if text else "timer"
        return str(words[f"late_{kind}" if late and not answer else kind]).format(text=answer or text, when=f"{datetime.fromtimestamp(due):%d.%m %H:%M}" if late else "")

    def _answer(self, job: Dict[str, Any]) -> str:
        """ "Hava durumunu söyle" every morning means the weather itself, not these words."""
        if job.get("kind") == NEWS or not job.get("text") or self.answer is None:
            return ""
        return self.answer(str(job["text"]), str(job.get("target") or self.cfg["language"]))

    def _draw_attention(self) -> None:
        """Lights, eyes and a sound of the board; the voice does not depend on them."""
        for name, method, value in (("interactions", "push_event", "event"), ("arduino", "sound_play", "sound")):
            service = self._services.get(name)
            if service is None or not self.cfg.get(value):
                continue
            try:
                getattr(service, method)(self.cfg[value])
            except Exception as exc:
                logger.debug("a reminder comes without %s: %s", name, exc)

    def _jobs(self) -> List[Dict[str, Any]]:
        return [job for job in self.scheduler.list_jobs() if job["kind"] == KIND]

    @staticmethod
    def _shown(job: Dict[str, Any]) -> Dict[str, Any]:
        now = datetime.now()
        moment = datetime.fromtimestamp(job["run_at"]) if job.get("run_at") else next_time(now, at=job["at"])
        return {
            "id": job["id"][len(_PREFIX):],
            "text": job["text"],
            "when": f"{moment:%Y-%m-%d %H:%M}",
            "in_minutes": max(0.0, round((moment - now).total_seconds() / 60, 2)),
            "every_day": not job.get("run_at"),
        }


class ReminderHandler(JobHandler):
    kind = KIND

    async def execute(self, context: JobContext) -> Any:
        return await context.services["reminders"].ring(context.job.metadata["job_config"])


class NewsHandler(ReminderHandler):
    kind = NEWS


def attach(scheduler: Scheduler, cfg: Dict[str, Any], services: Dict[str, Any]) -> Reminders:
    """Teach the scheduler to say reminders; to be done before it starts."""
    for handler in (ReminderHandler, NewsHandler):
        if get_job_registry().get(handler.kind) is None:
            get_job_registry().register(handler)
    reminders = Reminders(scheduler, cfg["reminders"], services)
    scheduler.add_service("reminders", reminders)
    return reminders


__all__ = ["KIND", "NEWS", "Reminders", "attach", "free_id", "meant_by", "next_time"]
