"""The weather as the language model reads it."""
from __future__ import annotations

from typing import Any, Dict, Optional

from modules.agent_core.services.weather import Day, Forecast, NoHome, Weather, sky

_NEAR = ("Today", "Tomorrow")


def _chance(wet: Optional[float], of: str = " wet") -> str:
    return "" if wet is None else f", {wet:.0f} %{of}"


def _day_line(number: int, day: Day) -> str:
    name = f"{_NEAR[number]}, {day.date:%A}" if number < len(_NEAR) else f"{day.date:%A}"
    parts = "".join(f"; {part.name} {sky(part.code)}, {round(part.temperature)} °C{_chance(part.wet)}" for part in day.parts)
    return (
        f"{name} ({day.date:%Y-%m-%d}): {sky(day.code)}, {round(day.low)} to {round(day.high)} °C"
        f"{_chance(day.wet, ' chance of rain or snow')}{parts}"
    )


def told(forecast: Forecast) -> str:
    now = (
        f"{forecast.place} now: {round(forecast.temperature)} °C, feels like {round(forecast.feels)}, {sky(forecast.code)}, "
        f"wind {forecast.wind:.0f} km/h."
    )
    return "\n".join([now, *(_day_line(number, day) for number, day in enumerate(forecast.days))])


class WeatherToolsMixin:
    settings: Dict[str, Any]
    _weather: Optional[Weather] = None

    @property
    def weather(self) -> Weather:
        if self._weather is None:
            self._weather = Weather(self.settings.get("weather"))
        return self._weather

    def get_weather(self, place: str = "", is_home: bool = False) -> str:
        try:
            kept = f"Home is {self.weather.live_in(place)} from now on.\n" if is_home and str(place or "").strip() else ""
            return kept + told(self.weather.forecast(place))
        except NoHome:
            return (
                "You do not know yet where the person lives. Ask which city it is. When they tell you, call get_weather "
                "again with that place and is_home=true."
            )
        except LookupError as exc:
            return f"There is no forecast: failed, {exc}. Ask for the name of the city."
        except Exception as exc:
            return f"There is no forecast: failed, the weather service cannot be reached ({type(exc).__name__}). Say so, do not guess."


__all__ = ["WeatherToolsMixin", "told"]
