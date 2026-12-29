"""The reminder tools against the scheduler's real routes."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from modules.agent_core.services.tool_progress import tool_result_succeeded
from modules.agent_core.services.tools.reminder_tools import ReminderToolsMixin
from modules.system_control.scheduler.api.router import get_router
from modules.system_control.scheduler.config_loader import load_config
from modules.system_control.scheduler.services.reminders import attach
from modules.system_control.scheduler.services.runner import Scheduler


@pytest.fixture
def robot():
    scheduler = Scheduler()
    app = FastAPI()
    app.include_router(get_router({}, scheduler, attach(scheduler, load_config(), {})))
    client = TestClient(app)

    class Robot(ReminderToolsMixin):
        _http = SimpleNamespace(
            get=client.get, delete=client.delete, post=lambda path, json_data: client.post(path, json=json_data)
        )

        @staticmethod
        def localize_speech_fn(_text, _language):
            return "", "tr"

    robot = Robot()
    robot.jobs = scheduler.list_jobs
    return robot


def test_set_list_and_cancel(robot) -> None:
    said = robot.set_reminder("ilacını iç", in_minutes=20)
    assert said.startswith("Set: [1] ilacını iç: ") and "(in 20 min)" in said
    assert robot.jobs()[0]["target"] == "tr"
    assert "every day" in robot.set_reminder("günaydın", at="07:00", every_day=True)

    assert "ilacını iç" in robot.list_reminders() and "07:00" in robot.list_reminders()
    unclear = robot.cancel_reminder("çamaşır")
    assert "Ask which one" in unclear and not tool_result_succeeded("x", "") and len(robot.jobs()) == 2
    assert robot.cancel_reminder("ilaç").startswith("Cancelled: [1]")
    assert robot.cancel_reminder("all").startswith("Cancelled: [2]")
    assert robot.list_reminders().startswith("No reminder")


def test_seconds_are_not_minutes(robot) -> None:
    said = robot.set_reminder("çayı ocaktan al", in_seconds=20)
    assert "(in 20 seconds)" in said and "(in 1.5 min)" in robot.set_reminder("mola", in_minutes=1, in_seconds=30)


@pytest.mark.parametrize("when", [{}, {"in_minutes": "biraz"}, {"at": "akşam"}, {"at": "00:00", "day": "today"}, {"in_minutes": -5}])
def test_what_could_not_be_set_is_not_told_as_set(robot, when) -> None:
    said = robot.set_reminder("çay", **when)
    assert "was not set" in said and not tool_result_succeeded("set_reminder", said)
    assert robot.jobs() == []


def test_the_scheduler_is_away() -> None:
    def away(*_a, **_k):
        raise ConnectionError("refused")

    robot = ReminderToolsMixin()
    robot._http = SimpleNamespace(get=away, post=away, delete=away)
    for said in (robot.set_reminder("çay", in_minutes=1), robot.list_reminders(), robot.cancel_reminder()):
        assert not tool_result_succeeded("set_reminder", said)


def test_what_it_is_for_is_not_lost_when_the_model_leaves_it_out(robot) -> None:
    robot.heard = "bir dakika sonra fırına bakmamı hatırlat"
    assert "[1] fırına bak: " in robot.set_reminder(in_minutes=1)
    robot.heard = "5 dakikalık zamanlayıcı kur"
    assert "[2] timer: " in robot.set_reminder(in_minutes=5)
    robot.heard = "olur, kur"  # an answer to a question of the robot
    assert "[3] timer: " in robot.set_reminder(in_minutes=7)


def test_the_time_that_was_said_is_not_lost_when_the_model_leaves_it_out(robot) -> None:
    robot.heard = "Her sabah sekizde hava durumunu söyle."
    said = robot.set_reminder()
    assert "hava durumunu söyle: every day, next " in said and "08:00" in said
    robot.heard = "on dakika sonra çayı almamı hatırlat"
    assert "(in 10 min)" in robot.set_reminder("çay") and "(in 3 min)" in robot.set_reminder("çay", in_minutes=3)
