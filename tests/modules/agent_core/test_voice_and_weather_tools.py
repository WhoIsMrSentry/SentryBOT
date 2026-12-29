"""The volume against the real settings route; the weather with recorded answers, never the internet."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
import requests
from fastapi import FastAPI
from starlette.testclient import TestClient

from modules.agent_core.services.tool_progress import tool_result_succeeded
from modules.agent_core.services.tools.voice_tools import VoiceToolsMixin
from modules.agent_core.services.tools.weather_tools import WeatherToolsMixin
from modules.agent_core.services.weather import Weather, sky
from modules.system_control.config_center.api.runtime import get_runtime_router
from modules.system_control.config_center.services.runtime_registry import RuntimeConfigRegistry


@pytest.fixture
def voice(tmp_path, monkeypatch):
    file = tmp_path / "agent.yaml"
    file.write_text("speak:\n  tts:\n    volume: 1.0   # yorum kalır\n", encoding="utf-8")
    monkeypatch.setattr("modules.system_control.config_center.api.runtime.resolve_agent_cfg_path", lambda: file)
    heard = []
    registry = RuntimeConfigRegistry()
    registry.register("speak", "tts.volume", type="float", default=1.0, minimum=0.05, maximum=1.5, apply_fn=heard.append)
    app = FastAPI()
    app.include_router(get_runtime_router(registry), prefix="/config")
    client = TestClient(app)

    class Robot(VoiceToolsMixin):
        settings: dict = {}
        _http = SimpleNamespace(get=client.get, post=lambda path, json_data: client.post(path, json=json_data))

    robot = Robot()
    robot.heard, robot.file = heard, file
    return robot


def test_quieter_and_louder(voice) -> None:
    said = voice.set_volume("quieter")
    assert tool_result_succeeded("set_volume", said) and "65%" in said and voice.heard == [0.65]
    assert voice.file.read_text(encoding="utf-8").endswith("volume: 0.65   # yorum kalır\n")
    voice.set_volume("louder")
    assert voice.heard[-1] == 1.0
    voice.set_volume(percent=70)
    assert voice.heard[-1] == 0.7


def test_never_silent(voice) -> None:
    for _ in range(12):
        said = voice.set_volume("quieter")
    assert min(voice.heard) == 0.1 and "as quiet as it can be" in said
    voice.set_volume(percent=0)
    assert min(voice.heard) == 0.1
    voice.set_volume("loudest")
    assert "as loud as it can be" in voice.set_volume("louder") and max(voice.heard) == 1.4


def test_a_file_that_cannot_be_written(voice) -> None:
    voice.file.write_text("speak: {}\n", encoding="utf-8")
    assert "goes back when the robot is switched off" in voice.set_volume("quieter") and voice.heard == [0.65]


def test_says_when_it_did_not_work(voice) -> None:
    assert not tool_result_succeeded("set_volume", voice.set_volume())
    voice._http = SimpleNamespace(get=lambda _path: (_ for _ in ()).throw(requests.ConnectionError("no")))
    assert not tool_result_succeeded("set_volume", voice.set_volume("louder"))


_PLACES = {
    "ankara": [{"name": "Ankara", "admin1": "Ankara", "population": 3517182, "latitude": 39.9, "longitude": 32.8}],
    "paris": [
        {"name": "Paris", "admin1": "Teksas", "population": 24782, "latitude": 33.6, "longitude": -95.5},
        {"name": "Paris", "admin1": "Île-de-France", "population": 2138551, "latitude": 48.8, "longitude": 2.3},
    ],
    "karşıyaka": [
        {"name": "Karşıyaka", "admin1": "Bitlis", "population": 651, "latitude": 38.7, "longitude": 42.7},
        {"name": "Karşıyaka", "admin1": "İzmir", "population": 339624, "latitude": 38.4, "longitude": 27.1},
    ],
}


def _forecast() -> dict:
    hours = 24 * 3
    return {
        "current": {
            "time": "2026-12-27T13:15", "temperature_2m": 9.2, "apparent_temperature": 6.2, "weather_code": 3,
            "wind_speed_10m": 10.7,
        },
        "daily": {
            "time": ["2026-12-27", "2026-12-28", "2026-12-29"], "weather_code": [61, 0, 99],
            "temperature_2m_max": [9.7, 7.4, 5.7], "temperature_2m_min": [3.0, -0.2, 1.4],
            "precipitation_probability_max": [95, 0, None],
        },
        "hourly": {
            "temperature_2m": [5.0] * hours, "weather_code": [0] * 18 + [61] * 6 + [0] * (hours - 24),
            "precipitation_probability": [10] * 18 + [95] * 6 + [0] * (hours - 24),
        },
    }


@pytest.fixture
def robot(tmp_path):
    asked = []

    def get(url, params, timeout):
        asked.append(params)
        found = {"results": _PLACES.get(params["name"].lower())} if "name" in params else _forecast()
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: found)

    class Robot(WeatherToolsMixin):
        settings = {}

    robot = Robot()
    robot._weather = Weather({"home_path": str(tmp_path / "home.json")}, get=get)
    robot.asked = asked
    return robot


def test_asks_for_the_city_once(robot) -> None:
    assert "Ask which city" in robot.get_weather() and not robot.asked
    assert robot.get_weather("Ankara", is_home=True).startswith("Home is Ankara")
    said = robot.get_weather()
    assert said.startswith("Ankara now: 9 °C, feels like 6, overcast")
    assert "Today, Sunday (2026-12-27): light rain, 3 to 10 °C, 95 %" in said and "Tomorrow, Monday" in said
    assert "0 to 7 °C" in said and "-0" not in said


def test_another_city_is_not_home(robot) -> None:
    robot.get_weather("Paris")
    assert "Ask which city" in robot.get_weather()


def test_the_rest_of_today_in_parts(robot) -> None:
    today = robot.get_weather("Ankara").splitlines()[1]
    assert "morning" not in today and "afternoon clear sky" in today and "evening light rain, 5 °C, 95 % wet" in today


@pytest.mark.parametrize(
    "name, found", [("Paris", "Paris, Île-de-France"), ("İzmir Karşıyaka", "Karşıyaka, İzmir"), ("Karşıyaka, Bitlis", "Karşıyaka, Bitlis")]
)
def test_the_right_one_of_many(robot, name, found) -> None:
    assert robot.weather.find(name)["name"] == found


def test_only_the_place_leaves_the_robot(robot) -> None:
    robot.get_weather("Ankara")
    allowed = {"name", "count", "language", "latitude", "longitude", "timezone", "forecast_days", "current", "daily", "hourly"}
    assert set().union(*robot.asked) <= allowed


def test_the_same_place_is_asked_once(robot) -> None:
    robot.get_weather("Ankara", is_home=True)
    before = len(robot.asked)
    robot.get_weather(), robot.get_weather()
    assert len(robot.asked) == before


def test_no_internet_and_no_such_place(robot) -> None:
    assert not tool_result_succeeded("get_weather", robot.get_weather("Yokköy"))

    def offline(*_args, **_kwargs):
        raise requests.ConnectionError("no route")

    robot._weather = Weather(robot.weather.cfg, get=offline)
    said = robot.get_weather("Ankara")
    assert not tool_result_succeeded("get_weather", said) and "do not guess" in said


def test_every_code_has_a_word() -> None:
    assert sky(0) == "clear sky" and sky(95, "tr") == "gök gürültülü fırtınalı" and sky(None) == ""
    assert robot_day().days[0].date == date(2026, 12, 27)


def robot_day():
    from modules.agent_core.services.weather import _read

    return _read("Ankara", _forecast())
