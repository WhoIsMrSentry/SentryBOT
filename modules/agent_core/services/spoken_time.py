"""Reads "yarın sabah sekizde ilacımı içmemi hatırlat" without a language model: when, and of what."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from modules.common.spoken_numbers import all_digits
from modules.system_control.scheduler.services.reminders import next_time

from .tool_picker import fold

_MINUTES = {"saniye": 1 / 60, "sec": 1 / 60, "dakika": 1, "dakka": 1, "dk": 1, "min": 1, "saat": 60, "hour": 60}
_UNITS_TR, _UNITS_EN = ("saat", "dakika", "saniye"), ("hour", "minute", "second")
_SPAN = re.compile(
    r"\b(?:in )?(?:(\d+)( bucuk)?|(yarim|half an)|(ceyrek)|an?) (saniye|dakika|dakka|dk|saat|second|minute|hour)"
    r"(?:lik|luk|s)?(?:y?[ae])?\b(?: (?:sonra(?:ya|sina|si)?|icinde|later|from now)\b)?"
)
_CLOCK = re.compile(
    r"(?P<named>\b(?:saat|at) )?\b(?P<hour>\d{1,2})(?:[:.](?P<minute>\d\d)|(?P<half> bucuk)(?P<case1>[dt]a|a)?)?"
    r"(?:['’](?P<case2>[dt][ae]|y?[aeiu]))?(?: ?(?P<half_day>am|pm)\b)?\b"
)
_NOT_READ = re.compile(r"\b(?:kala|geçe|geçiyor|past|quarter to)\b|(?:da|de) bir\b|\bher \d|\bevery \d", re.IGNORECASE)
_DAY = re.compile(
    r"\b(bugun|yarin|today|tomorrow|(?:pazartesi|sali|carsamba|persembe|cumartesi|cuma|pazar)(?= gun|\b)"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?: gunu)?\b"
)
_EVERY_DAY = re.compile(r"\b(?:her gun|every day|daily|her(?= sabah| aksam| gece)|every(?= morning| evening| night))\b")
_MORNING = re.compile(r"\b(?:sabah(?:leyin|a|i)?|(?:in the )?morning)\b")
_LATE = re.compile(r"\b(?:aksam(?:a|leyin)?|gece(?:ye)?|ogleden sonra|(?:in the )?(?:evening|afternoon)|(?:at )?night|tonight)\b")
_ORDER = re.compile(
    r"\b(?:bana|beni|lutfen|please|hey|bir|icin|diye|hatirlat\w*|haber ver\w*|uyandir\w*|alarm\w*|calar saat\w*|zamanlayici\w*|kronometre\w*"
    r"|kur(?:ar misin|sana|)?|ayarla\w*|baslat\w*|remind me(?: to)?|wake me(?: up)?|set|start|an?|timer|reminder|for|about)\b"
)
_WAKE = re.compile(r"\b(?:uyandir|wake me)")
_TO_DO = re.compile(r"\b(\w+?)m[ae](?:m[ıi]|y[ıi]|)$", re.IGNORECASE)  # "ilacımı içmemi" -> "ilacımı iç"


@dataclass(frozen=True)
class Reminder:
    """`arguments` are those of the tool `set_reminder`."""

    arguments: Dict[str, Any]
    when_tr: str
    when_en: str


def _span(minutes: float, names: Tuple[str, str, str], many: str = "") -> str:
    seconds = round(minutes * 60)
    counts = zip((seconds // 3600, seconds % 3600 // 60, seconds % 60), names)
    return " ".join(f"{count} {name}{many if count > 1 else ''}" for count, name in counts if count)


def _hour(match: "re.Match[str]", text: str, day: str, now: datetime) -> int:
    """The hour of 24 that is meant: "akşam sekizde" is 20, and "sekizde" is the next eight o'clock there is."""
    hour = int(match["hour"])
    if hour > 12 or match["half_day"] == "am" or _MORNING.search(text) or _WAKE.search(text) and not _LATE.search(text):
        return hour % 24 if hour != 12 or match["half_day"] != "am" else 0
    if match["half_day"] == "pm" or _LATE.search(text):
        if "gece" in text and (hour < 6 or hour == 12):
            return hour % 12
        return hour if hour == 12 else hour + 12
    if day not in ("", "bugun", "today"):
        return hour + 12 if hour < 6 else hour
    minute = _minute(match)
    return next((one for one in (hour, hour + 12) if (one, minute) > (now.hour, now.minute)), hour) % 24


def _minute(match: "re.Match[str]") -> int:
    return int(match["minute"] or 0) or (30 if match["half"] else 0)


def _clock(text: str) -> Optional["re.Match[str]"]:
    for match in _CLOCK.finditer(text):
        sure = match["named"] or match["minute"] or match["case1"] or match["case2"] or match["half_day"]
        if sure and int(match["hour"]) < 24 and int(match["minute"] or 0) < 60:
            return match
    return None


def _subject(words: str, cut: List[Tuple[int, int]]) -> str:
    """What is left of the sentence without the time and the order itself."""
    for begin, end in sorted(cut, reverse=True):
        words = f"{words[:begin]} {words[end:]}"
    left = " ".join(re.sub(r"[.,!?;:]+(?=\s|$)|(?<=\s)['’]\w+", " ", words).split())
    return _TO_DO.sub(r"\1", re.sub(r"^to ", "", left))


def read(sentence: str, now: Optional[datetime] = None) -> Optional[Reminder]:
    """None when no time is found, or one that is not understood for sure."""
    now = now or datetime.now()
    words = all_digits(str(sentence or "").strip())
    if _NOT_READ.search(words):
        return None
    text = fold(words)
    spans = list(_SPAN.finditer(text))
    cut = [match.span() for pattern in (_DAY, _EVERY_DAY, _MORNING, _LATE, _ORDER) for match in pattern.finditer(text)]
    if spans:
        minutes = sum(_length(match) for match in spans)
        arguments: Dict[str, Any] = {"in_minutes": round(minutes, 3)} if minutes >= 1 else {"in_seconds": round(minutes * 60)}
        when = f"{_span(minutes, _UNITS_TR)} sonra", f"in {_span(minutes, _UNITS_EN, 's')}"
        cut += [match.span() for match in spans]
    else:
        match = _clock(text)
        if match is None:
            return None
        day_match = _DAY.search(text)
        day = day_match[1] if day_match else ""
        at, every_day = f"{_hour(match, text, day, now):02d}:{_minute(match):02d}", bool(_EVERY_DAY.search(text))
        try:
            moment = next_time(now, at=at, day="" if every_day else day)
        except ValueError:
            return None
        arguments = {"at": at, **({"every_day": True} if every_day else {"day": f"{moment:%Y-%m-%d}"})}
        when = _said(moment, now, every_day)
        cut.append(match.span())
    subject = _subject(words, _joined(cut)) or ("uyan" if "uyandir" in text else "wake up" if _WAKE.search(text) else "")
    return Reminder({"text": subject, **arguments}, *when)


def _joined(cut: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    """Overlapping pieces as one."""
    out: List[Tuple[int, int]] = []
    for begin, end in sorted(cut):
        if out and begin <= out[-1][1]:
            out[-1] = (out[-1][0], max(end, out[-1][1]))
        else:
            out.append((begin, end))
    return out


def _length(match: "re.Match[str]") -> float:
    unit = next(size for name, size in _MINUTES.items() if match[5].startswith(name))
    number = int(match[1]) if match[1] else 0.5 if match[3] else 0.25 if match[4] else 1
    return (number + (0.5 if match[2] else 0)) * unit


def _said(moment: datetime, now: datetime, every_day: bool) -> Tuple[str, str]:
    clock, days = f"{moment:%H:%M}", (moment.date() - now.date()).days
    if every_day:
        return f"her gün saat {clock}", f"every day at {clock}"
    if days < 2:
        return f"{('bugün', 'yarın')[days]} saat {clock}", f"{('today', 'tomorrow')[days]} at {clock}"
    return f"{moment:%d.%m} günü saat {clock}", f"on {moment:%d.%m} at {clock}"


__all__ = ["Reminder", "read"]
