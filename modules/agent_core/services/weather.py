"""Weather now and in the next days, from Open-Meteo (https://open-meteo.com, CC BY 4.0, free, without a key).

Only the name of the place and its coordinates leave the robot. Where the person lives is asked once and kept in a file
of the robot, not in the settings that go to GitHub.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

import requests

from modules.cognitive_memory.services.text_utils import shared_words

DEFAULTS: Dict[str, Any] = {
    "places_url": "https://geocoding-api.open-meteo.com/v1/search",
    "forecast_url": "https://api.open-meteo.com/v1/forecast",
    "home_path": "data/home.json",
    "days": 7,
    "timeout_s": 6,
    "fresh_s": 600,
}

# WMO weather codes: (up to this code, English, Turkish)
_SKY: Tuple[Tuple[int, str, str], ...] = (
    (0, "clear sky", "açık"), (1, "mostly clear", "az bulutlu"), (2, "partly cloudy", "parçalı bulutlu"),
    (3, "overcast", "kapalı"), (48, "fog", "sisli"), (57, "drizzle", "çisentili"), (61, "light rain", "hafif yağmurlu"),
    (63, "rain", "yağmurlu"), (65, "heavy rain", "kuvvetli yağmurlu"), (67, "freezing rain", "buzlu yağmurlu"),
    (71, "light snow", "hafif karlı"), (73, "snow", "karlı"), (75, "heavy snow", "yoğun karlı"), (77, "snow grains", "karlı"),
    (81, "rain showers", "sağanak yağmurlu"), (82, "violent rain showers", "kuvvetli sağanaklı"),
    (86, "snow showers", "kar sağanaklı"), (99, "thunderstorm", "gök gürültülü fırtınalı"),
)


_PARTS = (("morning", 6, 12), ("afternoon", 12, 18), ("evening", 18, 24))
_DAYS_IN_PARTS = 2


def sky(code: Any, language: str = "en") -> str:
    known = next((words for words in _SKY if int(code if code is not None else -1) <= words[0]), None) if code is not None else None
    return "" if known is None else known[2 if language.startswith("tr") else 1]


@dataclass(frozen=True)
class Day:
    date: date
    code: Any
    low: float
    high: float
    wet: Optional[float]  # chance of rain or snow in percent
    parts: Tuple["Part", ...] = ()  # of the nearest days only


@dataclass(frozen=True)
class Part:
    """Some hours of a day."""

    name: str
    code: Any
    temperature: float
    wet: Optional[float]


@dataclass(frozen=True)
class Forecast:
    place: str
    temperature: float
    feels: float
    code: Any
    wind: float
    days: Tuple[Day, ...]


class NoHome(LookupError):
    """Nobody has said yet where the robot lives."""


class Weather:
    def __init__(self, cfg: Optional[Mapping[str, Any]] = None, get: Callable[..., Any] = requests.get) -> None:
        self.cfg = {**DEFAULTS, **dict(cfg or {})}
        self._get = get
        self._known: Dict[Tuple[float, float], Tuple[float, Forecast]] = {}

    def _ask(self, url: str, **params: Any) -> Dict[str, Any]:
        answer = self._get(url, params=params, timeout=float(self.cfg["timeout_s"]))
        answer.raise_for_status()
        return answer.json()

    def home(self) -> Dict[str, Any]:
        try:
            return json.loads(Path(self.cfg["home_path"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise NoHome("the home city is not known") from None

    def live_in(self, name: str) -> str:
        """This is home from now on; returns its full name."""
        place = self.find(name)
        path = Path(self.cfg["home_path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = path.with_name(path.name + ".new")
        fresh.write_text(json.dumps(place, ensure_ascii=False), encoding="utf-8")
        os.replace(fresh, path)
        return str(place["name"])

    def erase(self, meant: Callable[[str, bool], bool]) -> int:
        """Forget where home is when somebody asked to forget that."""
        try:
            named = meant(str(self.home()["name"]).partition(",")[0], False)
        except NoHome:
            return 0
        if named:
            Path(self.cfg["home_path"]).unlink(missing_ok=True)
        return int(named)

    def find(self, name: str) -> Dict[str, Any]:
        """The service knows single names. Of "İzmir Karşıyaka" one word is the place and the other says which one."""
        words = str(name).replace(",", " ").split()
        found = self._places(" ".join(words))
        for number in reversed(range(len(words) if len(words) > 1 and not found else 0)):
            others = " ".join(words[:number] + words[number + 1:])
            found = [one for one in self._places(words[number]) if shared_words(others, _region(one))]
            if found:
                break
        if not found:
            raise LookupError(f"no place called {name!r} was found")
        best = max(found, key=lambda one: int(one.get("population") or 0))  # there is a Paris in Texas too
        named = dict.fromkeys(str(best[part]) for part in ("name", "admin1") if best.get(part))
        return {"name": ", ".join(named), "latitude": best["latitude"], "longitude": best["longitude"]}

    def _places(self, name: str) -> List[Dict[str, Any]]:
        return self._ask(str(self.cfg["places_url"]), name=name, count=10, language="tr").get("results") or []

    def forecast(self, place: str = "") -> Forecast:
        """Raises ``NoHome``, another ``LookupError`` for an unknown place, or a ``requests`` error without internet."""
        where = self.find(place) if str(place or "").strip() else self.home()
        spot = (float(where["latitude"]), float(where["longitude"]))
        asked_at, known = self._known.get(spot, (0.0, None))
        if known is not None and time.monotonic() - asked_at < float(self.cfg["fresh_s"]):
            return known
        said = self._ask(
            str(self.cfg["forecast_url"]), latitude=spot[0], longitude=spot[1], timezone="auto",
            forecast_days=int(self.cfg["days"]), current="temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
            daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            hourly="temperature_2m,weather_code,precipitation_probability",
        )
        self._known = {spot: (time.monotonic(), _read(str(where["name"]), said))}
        return self._known[spot][1]


def _region(place: Mapping[str, Any]) -> str:
    return " ".join(str(place.get(part) or "") for part in ("admin1", "admin2", "country"))


def _read(place: str, said: Mapping[str, Any]) -> Forecast:
    now, daily = said["current"], said["daily"]
    hour_now = int(str(now["time"])[11:13])
    days: List[Day] = [
        Day(date.fromisoformat(day), code, low, high, wet, _parts(said["hourly"], number * 24, 0 if number else hour_now))
        for number, (day, code, low, high, wet) in enumerate(zip(
            daily["time"], daily["weather_code"], daily["temperature_2m_min"], daily["temperature_2m_max"],
            daily["precipitation_probability_max"],
        ))
    ]
    return Forecast(
        place, now["temperature_2m"], now["apparent_temperature"], now["weather_code"], now["wind_speed_10m"], tuple(days)
    )


def _parts(hourly: Mapping[str, Any], midnight: int, hour_now: int) -> Tuple[Part, ...]:
    """The day in three parts, without those that are over. The worst weather of the hours counts."""
    out = []
    for name, begin, end in _PARTS if midnight < _DAYS_IN_PARTS * 24 else ():
        hours = slice(midnight + max(begin, hour_now), midnight + end)
        codes, warm = hourly["weather_code"][hours], hourly["temperature_2m"][hours]
        wet = [chance for chance in hourly["precipitation_probability"][hours] if chance is not None]
        if codes and None not in codes and None not in warm:
            out.append(Part(name, max(codes), sum(warm) / len(warm), max(wet, default=None)))
    return tuple(out)


__all__ = ["Day", "Forecast", "NoHome", "Part", "Weather", "sky"]
