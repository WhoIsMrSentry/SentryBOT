"""A promised reminder is said: at its time, once the floor is free, also after a restart."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from modules.system_control.scheduler.api.router import get_router
from modules.system_control.scheduler.config_loader import load_config
from modules.system_control.scheduler.services.reminders import attach, next_time
from modules.system_control.scheduler.services.runner import Scheduler

NOW = datetime(2026, 12, 27, 15, 0)  # a Sunday


class Voice:
    def __init__(self, *answers) -> None:
        self.said, self.answers, self.is_speaking = [], list(answers), False

    def speak(self, text, **how):
        self.said.append((text, how))
        return self.answers.pop(0) if self.answers else {"ok": True}


@pytest.fixture
def make(tmp_path):
    def build(voice=None, **services):
        cfg = load_config()
        cfg["reminders"]["retry_delay_s"] = 0.05
        scheduler = Scheduler(persist_path=tmp_path / "jobs.json")
        return attach(scheduler, cfg, {"speak": voice or Voice(), **services})

    return build


def _let_it_run(reminders, seconds: float = 1.0, until=lambda: False) -> None:
    async def scenario():
        reminders.scheduler.start()
        end = time.monotonic() + seconds
        while time.monotonic() < end and not until():
            await asyncio.sleep(0.02)
        await reminders.scheduler.stop()

    asyncio.run(scenario())


def test_a_daily_question_is_answered_and_not_repeated(make) -> None:
    """ "Her sabah hava durumunu söyle" means the weather."""
    reminders = make()
    reminders.answer = lambda text, language: f"{language}: 9 derece" if "hava" in text else ""
    kept = {"kind": "reminder", "target": "tr"}
    assert reminders.sentence({**kept, "text": "hava durumunu söyle"}) == "tr: 9 derece"
    assert reminders.sentence({**kept, "text": "ilacını iç"}) == "Hatırlatma zamanı: ilacını iç"
    assert reminders.sentence({"kind": "news", "text": "hava kapısı"}) == "hava kapısı"


@pytest.mark.parametrize(
    ("when", "meant"),
    [
        ({"in_minutes": 20}, "2026-12-27 15:20"),
        ({"at": "18:30"}, "2026-12-27 18:30"),
        ({"at": "8:00"}, "2026-12-28 08:00"),  # eight o'clock is over today
        ({"at": "08.30", "day": "yarın"}, "2026-12-28 08:30"),
        ({"at": "9", "day": "Tomorrow"}, "2026-12-28 09:00"),
        ({"at": "16:00", "day": "pazar"}, "2026-12-27 16:00"),
        ({"at": "14:00", "day": "Pazar"}, "2027-01-03 14:00"),
        ({"at": "10:00", "day": "salı"}, "2026-12-29 10:00"),
        ({"at": "10:00", "day": "2027-02-01"}, "2027-02-01 10:00"),
    ],
)
def test_the_time_that_is_meant(when, meant) -> None:
    assert f"{next_time(NOW, **when):%Y-%m-%d %H:%M}" == meant


@pytest.mark.parametrize("when", [{}, {"at": "25:00"}, {"at": "10:00", "day": "bugün"}, {"at": "10:00", "day": "bir ara"}])
def test_an_unclear_time_is_refused(when) -> None:
    with pytest.raises(ValueError):
        next_time(NOW, **when)


def test_it_is_said_once_and_then_forgotten(make) -> None:
    voice, events, sounds = Voice(), [], []
    reminders = make(
        voice, interactions=SimpleNamespace(push_event=events.append), arduino=SimpleNamespace(sound_play=sounds.append)
    )
    reminders.set("ilacını iç", in_minutes=0.002, language="tr")

    _let_it_run(reminders, until=lambda: not reminders.all())

    assert voice.said == [("Hatırlatma zamanı: ilacını iç", {"language": "tr"})]
    assert (events, sounds) == (["reminder.due"], ["walle"])
    assert reminders.all() == []


def test_it_waits_until_nobody_talks(make) -> None:
    voice = Voice({"ok": True, "skipped": True}, {"ok": False, "error": "tts_unavailable"})
    reminders = make(voice)
    reminders.set(in_minutes=0.001)

    _let_it_run(reminders, until=lambda: not reminders.all())

    assert [text for text, _how in voice.said] == ["Süre doldu!"] * 3
    voice.is_speaking = True
    reminders.set(in_minutes=0.001)
    _let_it_run(reminders, 0.4)
    assert len(voice.said) == 3 and len(reminders.all()) == 1


def test_a_silent_board_does_not_stop_it(make) -> None:
    voice = Voice()

    def silent(_name):
        raise ConnectionError("board unreachable")

    reminders = make(voice, arduino=SimpleNamespace(sound_play=silent))
    reminders.set("çay", in_minutes=0.001)
    _let_it_run(reminders, until=lambda: not reminders.all())
    assert len(voice.said) == 1


def test_what_was_missed_is_said_after_the_restart(make) -> None:
    before = make()
    before.set("ilacını iç", in_minutes=10)
    before.set("su iç", at="09:00", every_day=True)
    job = next(job for job in before.scheduler.list_jobs() if job["run_at"])
    before.scheduler.add_or_update_job({**job, "run_at": time.time() - 7200}, persist=True)

    voice = Voice()
    after = make(voice)
    _let_it_run(after, until=lambda: len(after.all()) == 1)

    assert len(voice.said) == 1
    assert voice.said[0][0].startswith("Geç kaldım, ") and voice.said[0][0].endswith("ilacını iç")
    assert [(one["text"], one["when"][-5:], one["every_day"]) for one in after.all()] == [("su iç", "09:00", True)]


def test_one_unreadable_entry_does_not_lose_the_others(make, tmp_path) -> None:
    make().set("ilaç", in_minutes=10)
    path = tmp_path / "jobs.json"
    path.write_text(path.read_text().replace("[", '["?", {"id": "x", "at": "99:99"},', 1))
    assert [one["text"] for one in make().all()] == ["ilaç"]


def test_the_same_thing_is_kept_once_and_a_timer_needs_no_words(make) -> None:
    reminders = make()
    first = reminders.set("Çayı  ocaktan al", at="23:59")
    assert reminders.set("Çayı ocaktan al", at="23:59") == {**first, "in_minutes": pytest.approx(first["in_minutes"], abs=0.2)}
    reminders.set("Çayı ocaktan al", at="23:59", every_day=True)
    reminders.set("Fırını kapat", at="23:59")
    assert len(reminders.all()) == 3
    assert reminders.set("Zamanlayıcı bitti", in_minutes=1)["text"] == ""


def test_cancel_by_words_by_id_and_all(make) -> None:
    reminders = make()
    for text in ("ilacını iç", "Ayşe'yi ara", "toplantı var"):
        reminders.set(text, in_minutes=30)

    assert [one["text"] for one in reminders.cancel("ilaç hatırlatması")] == ["ilacını iç"]
    with pytest.raises(LookupError):
        reminders.cancel("")
    with pytest.raises(LookupError):
        reminders.cancel("çamaşır")
    assert [one["text"] for one in reminders.cancel("3")] == ["toplantı var"]
    assert [one["text"] for one in reminders.cancel("")] == ["Ayşe'yi ara"]  # the only one left
    reminders.set("bir", in_minutes=1), reminders.set("iki", in_minutes=1)
    assert len(reminders.cancel("hepsini")) == 2 and reminders.cancel("") == []


def test_the_routes(make) -> None:
    reminders = make()
    app = FastAPI()
    app.include_router(get_router({}, reminders.scheduler, reminders))
    client = TestClient(app)

    made = client.post("/scheduler/reminders", json={"text": "çay", "in_minutes": 5}).json()["reminder"]
    assert made["in_minutes"] == pytest.approx(5, abs=0.2) and not made["every_day"]
    assert "over already" in client.post("/scheduler/reminders", json={"at": "0:00", "day": "today"}).json()["error"]
    assert client.get("/scheduler/reminders").json()["reminders"][0]["text"] == "çay"
    assert client.delete("/scheduler/reminders", params={"which": "çay"}).json()["cancelled"][0]["id"] == made["id"]
    assert not client.delete("/scheduler/reminders", params={"which": "çay"}).json()["cancelled"]
