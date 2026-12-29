"""Pressing a line of the log shows the robot as it stood then."""
from __future__ import annotations

import logging
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from modules.runtime_console.api.router import get_router
from modules.runtime_console.config_loader import load_config
from modules.runtime_console.services import moments as mod
from modules.runtime_console.services.moments import Moments

from .conftest import started_robot


@pytest.fixture
def moments(robot):
    return Moments(started_robot(robot), {**load_config()["stage"]["moments"], "look_every_s": 0.02}, robot.story)


def _states(moments, line):
    return [picture["state"] for picture in moments.of(line)]


def _until(ready):
    deadline = time.time() + 5
    while not ready() and time.time() < deadline:
        time.sleep(0.01)
    assert ready()


def test_a_line_keeps_how_the_robot_stood(robot, moments):
    moments.take(1)
    robot.world["distance_front_cm"] = 20.0
    moments.take(2)
    assert [moments.of(line)[0]["sonar"] for line in (1, 2)] == [84.0, 20.0]
    assert moments.of(1)[0]["eyes"] == "AAAA" and moments.of(1)[0]["leds"]


def test_a_repeated_line_shows_the_last_time(robot, moments):
    moments.take(1)
    robot.world["distance_front_cm"] = 20.0
    moments.take(1)
    assert [picture["sonar"] for picture in moments.of(1)] == [20.0]


def test_a_conversation_has_a_picture_of_every_step(robot, moments):
    robot.speech.ears.called = True
    moments.take(7, talk=True)
    moments.take(7, talk=True)
    robot.speech.ears.called = False
    robot.finder.looking_for = "anahtar"
    moments.take(7, talk=True)
    robot.finder.looking_for = ""
    robot.sound.voice = 0.4
    moments.take(7, talk=True)
    robot.sound.voice = None
    moments.take(7, talk=True)  # back to rest: no picture of its own
    assert _states(moments, 7) == ["dinliyor", "ariyor", "konusuyor"]


def test_old_moments_are_forgotten(robot):
    few = Moments(started_robot(robot), {"keep": 3, "look_every_s": 1}, robot.story)
    for line in range(1, 6):
        few.take(line)
    assert [bool(few.of(line)) for line in range(1, 6)] == [False, False, True, True, True]


def test_it_follows_the_log_and_rests_when_the_talk_is_over(robot, moments, monkeypatch):
    monkeypatch.setattr(mod, "_STILL_SPEAKS_S", 0.1)
    moments.start()
    robot.story.feed("camera", logging.WARNING, "Camera hardware unavailable: no sensor", time.time())
    robot.story.feed("autonomy.vocal", logging.INFO, "Heard: Anahtarım nerede?", time.time(), "t1")
    line, talk = (event["id"] for event in robot.story.since()[1])
    _until(lambda: moments.of(line) and moments.of(talk))
    robot.sound.voice = 0.4
    _until(lambda: _states(moments, talk)[-1] == "konusuyor")
    robot.sound.voice = None
    robot.story.feed("autonomy.vocal", logging.INFO, "Turn finished", time.time(), "t1")
    monkeypatch.setattr(robot.story, "current", lambda: None)
    _until(lambda: moments._talk == 0)


def test_a_picture_that_fails_adds_no_line_to_the_log(robot, moments, monkeypatch, caplog):
    broken = iter([RuntimeError("no picture")])
    take = moments.take

    def fails_once(line, talk=False):
        for error in broken:
            raise error
        take(line, talk)

    monkeypatch.setattr(moments, "take", fails_once)
    moments.start()
    with caplog.at_level(logging.INFO):
        for number in range(2):
            robot.story.feed("camera", logging.WARNING, f"Camera hardware unavailable: {number}", time.time())
            time.sleep(0.05)
        last = robot.story.since()[1][-1]["id"]
        _until(lambda: moments.of(last))
    assert not [record for record in caplog.records if record.name == "runtime_console.moments"]


def test_the_page_can_ask_for_a_moment(robot, moments):
    moments.take(4)
    app = FastAPI()
    app.include_router(get_router(started_robot(robot), moments=moments))
    client = TestClient(app)
    assert client.get("/runtime_console/moment/4").json()["pictures"][0]["state"] == "bosta"
    assert client.get("/runtime_console/moment/99").json() == {"ok": True, "pictures": []}
