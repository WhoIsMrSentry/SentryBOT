""" "Tell me when somebody comes": it is noticed once, only when it is true, and also after a restart."""
from __future__ import annotations

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from modules.system_control.scheduler.api.router import get_router
from modules.system_control.scheduler.config_loader import load_config
from modules.system_control.scheduler.services import watches as watches_module
from modules.system_control.scheduler.services.reminders import NEWS, attach
from modules.system_control.scheduler.services.runner import Scheduler
from modules.system_control.scheduler.services.watches import attach_watches
from modules.vlm_bridge.services.people_watch import PeopleWatch


class Voice:
    is_speaking = False

    def __init__(self) -> None:
        self.said = []

    def speak(self, text, **how):
        self.said.append(text)
        return {"ok": True}


class Room:
    """People as the camera module reports them, and a clock that a test can turn."""

    def __init__(self, monkeypatch) -> None:
        self.now, self.camera, self.faces, self._people = 1000.0, True, ["Emir", "Ayşe"], {}
        self.watch = PeopleWatch()
        monkeypatch.setattr(watches_module.time, "monotonic", lambda: self.now)

    def there(self, *names) -> None:
        self._people = names

    def look(self):
        """One picture; everybody stands at a place of their own."""
        boxes = [{"bbox": [100 + 300 * i, 100, 200 + 300 * i, 220], "name": name, "confidence": 0.9} for i, name in enumerate(self._people)]
        self.watch.told(boxes, self.now)
        return self.watch.results(self.now) if self.camera else None


@pytest.fixture
def make(tmp_path):
    def build():
        cfg = load_config()
        cfg["reminders"]["retry_delay_s"] = 0.05
        scheduler = Scheduler(persist_path=tmp_path / "jobs.json")
        voice = Voice()
        watches = attach_watches(attach(scheduler, cfg, {"speak": voice}), cfg)
        watches.voice = voice
        return watches

    return build


@pytest.fixture
def robot(make, monkeypatch):
    watches = make()
    watches.room = room = Room(monkeypatch)
    watches.senses.people, watches.senses.faces = room.look, lambda: room.faces
    return watches


def _pass(robot, seconds: float) -> list:
    """What is noticed while this time goes by."""
    noticed = []
    for _ in range(int(seconds * 2)):
        robot.room.now += 0.5
        noticed += [said for job in robot.scheduler.list_jobs() if job["kind"] == "watch" and (said := robot.look(job))]
    return noticed


def test_somebody_who_comes_is_told_once(robot) -> None:
    robot.set("comes", by="Emir", language="tr")
    assert _pass(robot, 5) == []

    robot.room.there("Ayşe")

    assert _pass(robot, 10) == ["Emir, Ayşe geldi."]
    assert robot.all() == [] and robot.happened[0]["what"] == "Ayşe geldi."


def test_whoever_asked_and_looks_aside_has_not_come(robot) -> None:
    """The face is lost when somebody looks down at a phone. That is no visit, whether the face is known or not."""
    for name in ("Emir", "Unknown"):
        robot.room.there(name)
        _pass(robot, 5)
        robot.set("comes", by="Emir")
        _pass(robot, 5)
        for away in (3, 12):
            robot.room.there()
            assert _pass(robot, away) == []
            robot.room.there(name)
            assert _pass(robot, 8) == [], name


def test_the_one_who_asked_comes_back_later(robot) -> None:
    robot.room.there("Emir")
    robot.set("comes")
    assert robot.all()[0]["by"] == "Emir"  # nobody else was there
    _pass(robot, 5)
    robot.room.there()
    _pass(robot, 60)
    robot.room.there("Emir")
    assert _pass(robot, 10) == []
    robot.room.there("Emir", "Unknown")
    assert _pass(robot, 10) == ["Emir, biri geldi."]


def test_a_wrong_picture_is_nobody(robot) -> None:
    robot.set("comes")
    _pass(robot, 2)
    robot.room.there("Unknown")
    robot.room.now += 0.5
    robot.room.look()  # one picture only
    robot.room.there()
    assert _pass(robot, 10) == []


def test_a_named_person_a_stranger_and_every_time(robot) -> None:
    robot.set("comes", "Ayşe", "Anahtar masanın üstünde.")
    robot.set("comes", "yabancı biri", every_time=True)
    _pass(robot, 2)
    robot.room.there("Emir")
    assert _pass(robot, 10) == []
    robot.room.there("Emir", "Ayşe")
    assert _pass(robot, 10) == ["Anahtar masanın üstünde."]
    for _visit in range(2):
        robot.room.there("Emir", "Ayşe", "Unknown")
        assert _pass(robot, 10) == ["Haberin olsun, tanımadığım biri geldi."]
        robot.room.there("Emir", "Ayşe")
        assert _pass(robot, 40) == []


def test_who_is_told_apart_later_came_only_once(robot) -> None:
    robot.set("comes", every_time=True)
    _pass(robot, 2)
    robot.room.there("Unknown")
    assert _pass(robot, 6) == ["Haberin olsun, biri geldi."]
    robot.room.there("Ayşe")  # the same person at the same place, seen from the front now
    assert _pass(robot, 6) == []


def test_somebody_leaves(robot) -> None:
    robot.room.there("Ayşe", "Emir")
    robot.set("leaves", "Ayşe")
    robot.set("leaves")
    _pass(robot, 5)
    robot.room.there("Emir")
    assert _pass(robot, 30) == []  # she may only have bent down
    assert _pass(robot, 60) == ["Haberin olsun, Ayşe gitti galiba, bir süredir görmüyorum."]
    robot.room.there()
    assert _pass(robot, 90) == ["Haberin olsun, bir süredir kimseyi görmüyorum."]


def test_a_stranger_leaves_and_the_others_stay(robot) -> None:
    robot.set("leaves", "yabancı")
    robot.room.there("Emir", "Unknown")
    assert _pass(robot, 10) == []
    robot.room.there("Emir")
    assert _pass(robot, 90) == ["Haberin olsun, tanımadığım kişi gitti galiba, bir süredir görmüyorum."]


def test_nothing_is_guessed_while_the_camera_is_off(robot) -> None:
    robot.set("comes", every_time=True)
    robot.set("leaves", every_time=True)
    robot.room.there("Ayşe")
    _pass(robot, 5)
    robot.room.camera = False
    assert _pass(robot, 100) == []
    robot.room.camera = True
    assert _pass(robot, 10) == []  # who stands there now may have stood there all the time


def test_a_thing_and_the_battery(robot) -> None:
    thing, battery = {}, [50.0]
    robot.senses.thing = lambda _name: thing or None
    robot.senses.battery = lambda: battery[0]
    robot.set("thing_seen", "anahtar", every_time=True)
    robot.set("battery_low", percent=30, every_time=True)
    thing.update(place="masanın üstünde", seen_at=time.time() - 60)  # seen before anybody asked
    assert _pass(robot, 1) == []
    thing["seen_at"], battery[0] = time.time() + 1, 29.0
    assert _pass(robot, 2) == ["Haberin olsun, anahtar görüş alanımda, masanın üstünde.", "Haberin olsun, pilim azaldı, yüzde 29 kaldı."]
    battery[0] = 33.0
    assert _pass(robot, 1) == []
    battery[0] = 60.0
    _pass(robot, 1)
    battery[0] = 30.0
    assert len(_pass(robot, 2)) == 1
    battery[0] = None
    assert _pass(robot, 1) == []


def test_a_task_ends_at_its_time(robot, monkeypatch) -> None:
    robot.set("comes", until="23:59")
    robot.set("comes", "Ayşe")
    monkeypatch.setattr(watches_module.time, "time", lambda now=time.time(): now + 2 * 86400)
    _pass(robot, 1)
    assert [one["who"] for one in robot.all()] == ["Ayşe"]
    monkeypatch.setattr(watches_module.time, "time", lambda now=time.time(): now + 40 * 86400)
    _pass(robot, 1)
    assert robot.all() == []


@pytest.mark.parametrize(
    ("wanted", "problem"),
    [
        ({"event": "rains"}, "unknown event"), ({"event": "thing_seen"}, "which thing"), ({"event": "comes", "who": "ben"}, "ask for the name"),
        ({"event": "comes", "until": "akşam"}, "HH:MM"), ({"event": "leaves", "who": "Kerem"}, "does not know the face of Kerem"),
    ],
)
def test_what_is_unclear_is_not_set(robot, wanted, problem) -> None:
    with pytest.raises(ValueError, match=problem):
        robot.set(**wanted)
    assert robot.all() == []


def test_the_same_task_is_kept_once_and_there_is_a_limit(robot) -> None:
    robot.cfg = {**robot.cfg, "most": 2}
    robot.set("comes", "Ayşe")
    robot.set("comes", "ayşe", "Hoş geldin!")
    assert [one["say"] for one in robot.all()] == ["Hoş geldin!"]
    robot.set("comes")
    with pytest.raises(ValueError, match="already"):
        robot.set("leaves")


def test_it_is_said_honestly_what_stands_in_the_way(robot) -> None:
    hint = lambda *what: robot.hint(robot.set(*what))  # noqa: E731
    assert hint("comes") == hint("comes", "Ayşe") == ""
    robot.room.there("Ayşe")
    robot.room.look()
    assert "is here now" in hint("comes", "Ayşe") and hint("leaves", "Ayşe") == ""
    assert "battery" in hint("battery_low")
    robot.room.camera = False
    assert "camera is off" in hint("comes", "Ayşe")


def test_it_is_said_aloud_and_the_brain_knows_it_after_a_restart(make, monkeypatch) -> None:
    make().set("comes", by="Emir", language="tr")

    robot, remembered, start = make(), [], time.monotonic()
    robot.reminders.remember = remembered.append
    here = {"name": "Ayşe", "track_id": 1, "here_for_s": 5.0, "seen_ago_s": 0.0}
    robot.senses.people = lambda: [here] if time.monotonic() - start > 1.0 else []

    async def scenario() -> None:
        robot.scheduler.start()
        while not robot.voice.said and time.monotonic() - start < 8:
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.1)
        await robot.scheduler.stop()

    asyncio.run(scenario())
    assert robot.voice.said == remembered == ["Emir, Ayşe geldi."]
    assert not [job for job in robot.scheduler.list_jobs() if job["kind"] in ("watch", NEWS)]


def test_jobs_that_come_and_go_together_are_all_on_the_disk(make, caplog) -> None:
    """Every task looks in a thread of its own; the file must never go back to an older list."""
    robot = make()
    robot.scheduler.jobs.clear()
    with ThreadPoolExecutor(8) as threads:
        list(threads.map(lambda n: robot.scheduler.add_or_update_job({"id": f"j{n}", "kind": NEWS}, persist=True), range(60)))
    assert "Failed to persist" not in caplog.text
    assert {f"j{n}" for n in range(60)} <= set(make().scheduler.jobs)


def test_over_http(robot) -> None:
    app = FastAPI()
    app.include_router(get_router({}, robot.scheduler, robot.reminders, robot))
    client = TestClient(app)
    robot.room.camera = False
    made = client.post("/scheduler/watches", json={"event": "comes", "who": "Ayşe"}).json()
    assert made["ok"] and "camera is off" in made["hint"]
    assert "unknown event" in client.post("/scheduler/watches", json={"event": "x"}).json()["error"]
    client.post("/scheduler/watches", json={"event": "comes"})
    assert client.delete("/scheduler/watches").json()["error"] == "several fit"
    assert client.delete("/scheduler/watches", params={"which": "Ayşe"}).json()["cancelled"][0]["id"] == made["watch"]["id"]
    assert len(client.get("/scheduler/watches").json()["watches"]) == 1
