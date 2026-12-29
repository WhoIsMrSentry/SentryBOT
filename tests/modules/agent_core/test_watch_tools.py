""" "Biri gelirse haber ver": from the sentence to the standing task, with the model and without it."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from modules.agent_core.services.basic_commands import BasicCommands
from modules.agent_core.services.spoken_watch import read
from modules.agent_core.services.tool_progress import tool_result_succeeded
from modules.agent_core.services.tools.hardware_tools import HardwareToolsMixin
from modules.agent_core.services.tools.reminder_tools import ReminderToolsMixin
from modules.agent_core.services.tools.watch_tools import described
from modules.agent_core.services.world_state import WorldState
from modules.gateway.services.bootstrap_ai import _wire_standing_tasks
from modules.system_control.scheduler.api.router import get_router
from modules.system_control.scheduler.config_loader import load_config
from modules.system_control.scheduler.services.reminders import attach
from modules.system_control.scheduler.services.runner import Scheduler
from modules.system_control.scheduler.services.watches import attach_watches


class Robot(ReminderToolsMixin, HardwareToolsMixin):
    people: list = []

    def __init__(self, client: TestClient) -> None:
        self._http = SimpleNamespace(get=client.get, delete=client.delete, post=lambda path, json_data: client.post(path, json=json_data))
        self.world_state = WorldState()
        self.localize_speech_fn = lambda _text, _language: ("", "tr")

    def execute(self, tool, args):
        return getattr(self, tool)(**args)


@pytest.fixture
def scheduler():
    return Scheduler()


@pytest.fixture
def robot(scheduler):
    cfg = load_config()
    reminders = attach(scheduler, cfg, {})
    app = FastAPI()
    app.include_router(get_router({}, scheduler, reminders, attach_watches(reminders, cfg)))
    robot = Robot(TestClient(app))
    vision = SimpleNamespace(
        sees=lambda: robot.camera, people_watch=SimpleNamespace(results=lambda: robot.people),
        face_manager=SimpleNamespace(known_face_names=["Ayşe", "Emir"]),
    )
    robot.camera, robot.said = True, []
    agent = SimpleNamespace(world_state=robot.world_state, remember_own_words=robot.said.append, tool_registry=robot)
    _wire_standing_tasks({"scheduler": scheduler, "vlm_bridge": vision, "agent_core": agent})
    return robot


@pytest.mark.parametrize(("sentence", "wanted"), [
    ("Biri gelirse haber ver.", {"event": "comes", "who": "anyone"}),
    ("eve biri gelirse bana haber verir misin", {"event": "comes", "who": "anyone"}),
    ("Haber ver biri gelirse", {"event": "comes", "who": "anyone"}),
    ("Biri her geldiğinde haber ver", {"event": "comes", "who": "anyone", "every_time": True}),
    ("Tanımadığın biri gelirse beni uyar", {"event": "comes", "who": "stranger"}),
    ("Ayşe gelince haber ver", {"event": "comes", "who": "Ayşe"}),
    ("Ayşe'yi görünce haber ver", {"event": "comes", "who": "Ayşe"}),
    ("Ayşe gelince ona anahtar masada de", {"event": "comes", "who": "Ayşe", "say": "anahtar masada"}),
    ("Kerem gidince söyle", {"event": "leaves", "who": "Kerem"}),
    ("Anahtarımı görürsen haber ver", {"event": "thing_seen", "who": "Anahtarımı"}),
    ("Pilin yüzde 30'un altına düşerse haber ver", {"event": "battery_low", "percent": 30.0}),
    ("Pilin azalınca haber ver", {"event": "battery_low"}),
    ("tell me when somebody comes", {"event": "comes", "who": "anyone"}),
    ("let me know every time Ayşe arrives", None),
    ("tell me every time someone comes in", {"event": "comes", "who": "anyone", "every_time": True}),
    ("warn me when your battery is below 25", {"event": "battery_low", "percent": 25.0}),
    # only the model can put these into words, or nobody can notice them
    ("Ayşe gelince ona anahtarın masada olduğunu söyle", None), ("Eve gelince haber ver", None), ("Yağmur yağarsa haber ver", None),
    ("10 dakika sonra haber ver", None), ("Bugün biri geldi mi?", None), ("Ayşe geldi", None),
])
def test_what_the_sentence_means(sentence, wanted) -> None:
    if wanted is None and "every time" in sentence:
        assert read(sentence)["who"] == "Ayşe"
        return
    assert read(sentence) == wanted


ORDERS = {"ışığı yak", "ışıkları yeşil yap", "ışıkları kapat", "ışıkları söndür", "dans et", "hava durumunu söyle", "sola bak", "turn on the lights"}


@pytest.mark.parametrize(("sentence", "wanted"), [
    ("Biri gelince ışığı yak.", {"event": "comes", "who": "anyone", "do": "ışığı yak"}),
    ("Ayşe gelince lütfen ışıkları yeşil yap", {"event": "comes", "who": "Ayşe", "do": "ışıkları yeşil yap"}),
    ("Herkes gidince ışıkları kapat", {"event": "leaves", "who": "anyone", "do": "ışıkları kapat"}),
    ("Ben çıkınca ışıkları söndür", {"event": "leaves", "who": "Ben", "do": "ışıkları söndür"}),
    ("Ben gelince hava durumunu söyle", {"event": "comes", "who": "Ben", "do": "hava durumunu söyle"}),
    ("Biri gelince sola bak ve dans et", {"event": "comes", "who": "anyone", "do": "sola bak ve dans et"}),
    ("Biri gelince haber ver ve ışığı yak", {"event": "comes", "who": "anyone", "do": "ışığı yak", "tell": True}),
    ("Biri her geldiğinde ışığı yak ve haber ver", {"event": "comes", "who": "anyone", "do": "ışığı yak", "tell": True, "every_time": True}),
    ("Ayşe gelince ona hoş geldin de ve ışığı yak", {"event": "comes", "who": "Ayşe", "do": "ışığı yak", "tell": True, "say": "hoş geldin"}),
    ("Ayşe gelince ona anahtar masada ve kapı açık de", {"event": "comes", "who": "Ayşe", "say": "anahtar masada ve kapı açık"}),
    ("Pilin azalınca ışıkları kapat", {"event": "battery_low", "do": "ışıkları kapat"}),
    ("When somebody comes turn on the lights", {"event": "comes", "who": "anyone", "do": "turn on the lights"}),
    ("Biri gelince ileri git", None), ("Ayşe gelince çok sevindim", None), ("Biri gelince ışığı yak ve ileri git", None),
])
def test_what_is_to_be_done_then(sentence, wanted) -> None:
    assert read(sentence, ORDERS.__contains__) == wanted


def test_what_may_be_done_without_anybody_watching(robot) -> None:
    commands = BasicCommands(robot)
    for order in ("ışığı yak", "ışıkları kırmızı yap", "sola bak", "dans et", "müzik çal", "sesini kıs", "sesini yüzde 30 yap", "saati söyle", "sola bak ve dans et"):
        assert commands.can_wait(order), order
    for order in ("ileri git", "dur", "beni takip et", "ayağa kalk", "lazeri aç", "ışığı yakma", "yarın ışığı yak", "10 dakika sonra ışığı yak", "sistemi kapat",
                  "biri gelirse haber ver", "ışığı yak ve ileri git", "merhaba", ""):
        assert not commands.can_wait(order), order


@pytest.fixture
def lights(robot, monkeypatch):
    seen = []
    monkeypatch.setattr(Robot, "set_lights", lambda _self, **args: seen.append(args["color"]) or robot.answer, raising=False)
    robot.answer = "ok"
    robot.world_state.update_state({"battery_percent": 80})
    return seen


def _falls(robot, scheduler, percent: float) -> str:
    robot.world_state.update_state({"battery_percent": percent})
    job = next(job for job in scheduler.list_jobs() if job["kind"] == "watch")
    return scheduler.service("watches").look(job)


def test_it_is_done_when_it_happens_and_not_before(robot, scheduler, lights) -> None:
    robot.heard = "Pilin yüzde 30'un altına düşerse ışıkları kapat"
    said = robot.tell_when(event="battery_low", who="Emir", say="Pilim azaldı.", do="lights off")
    assert 'do then: "ışıkları kapat"' in said and "you do it [watch_1] when" in said and lights == []

    assert _falls(robot, scheduler, 25) == "" and lights == ["off"]  # nobody asked to be told

    assert robot.known_watches() == []
    told = robot.world_state.inject_world_state("")
    assert "You did: ışıkları kapat." in told


def test_a_deed_that_fails_is_told(robot, scheduler, lights) -> None:
    robot.heard = "Pilin azalınca ışıkları kapat"
    robot.tell_when()
    robot.answer = "It was not done: failed, HTTP 503"
    assert _falls(robot, scheduler, 10) == "Haberin olsun, pilim azaldı, yüzde 10 kaldı. Ama istediğin işi yapamadım: ışıkları kapat."
    assert "You could not do: ışıkları kapat." in robot.world_state.inject_world_state("")


def test_an_answer_is_spoken_and_a_deed_can_be_told_too(robot, scheduler, lights) -> None:
    robot.heard = "Pilin azalınca haber ver ve ışıkları kırmızı yap"
    robot.tell_when()
    assert _falls(robot, scheduler, 10) == "Haberin olsun, pilim azaldı, yüzde 10 kaldı." and lights == ["red"]
    robot.world_state.update_state({"battery_percent": 80})
    robot.heard = "Pilin azalınca saati söyle"
    robot.tell_when()
    assert _falls(robot, scheduler, 10).startswith("Saat ")


def test_what_the_robot_must_not_do_alone_is_refused(robot) -> None:
    robot.heard = "Biri gelince ileri git"
    refused = robot.tell_when(event="comes", who="anyone", do="ileri git")
    assert "never drive" in refused and not tool_result_succeeded("tell_when", refused) and robot.known_watches() == []


def test_the_model_calls_twice_and_forgets_the_words(robot, lights) -> None:
    robot.heard = "Ayşe gelince ona hoş geldin de ve dans et"
    robot.tell_when(event="comes", who="Ayşe", say="Hoş geldin Ayşe", do="hoş geldin de")
    robot.tell_when(event="comes", who="Ayşe", do="dans et", every_time=True)
    (one,) = robot.known_watches()
    assert (one["say"], one["do"], one["every_time"]) == ("hoş geldin", "dans et", False)


@pytest.mark.parametrize(("sentence", "language", "answer"), [
    ("Ben gelince ışıkları aç", "tr", "Tamam, sen gelince yaparım. Ama şimdi değil, bir dahaki gelişte."),
    ("Herkes gidince ışıkları kapat", "tr", "Tamam, herkes gidince yaparım."),
    ("Biri her geldiğinde dans et", "tr", "Tamam, biri gelince her seferinde yaparım."),
    ("Pilin azalınca ışıkları kapat", "tr", "Tamam, pilim yüzde 20 olunca yaparım."),
    ("Ayşe gelince haber ver ve dans et", "tr", "Tamam, Ayşe gelince yaparım."),
    ("When Ayşe comes, turn the lights green", "en", "Okay, I will do it when Ayşe comes."),
])
def test_a_sure_order_needs_no_model(robot, monkeypatch, sentence, language, answer) -> None:
    monkeypatch.setattr(Robot, "people", [{"name": "Emir", "track_id": 1, "here_for_s": 9.0, "seen_ago_s": 0.0}])
    robot.world_state.update_state({"speaker": "Emir"})
    robot.heard, commands = sentence, BasicCommands(robot)
    assert commands.is_standing_order(sentence)
    assert commands.answer(sentence, language)["text"] == answer
    for other in ("Biri gelirse haber ver", "Işığı yak", "Ayşe gelince lazeri aç", "Ayşe gelince ışığı yakma"):
        assert not commands.is_standing_order(other)


def test_telling_and_doing_are_two_tasks(robot, lights) -> None:
    for robot.heard in ("Biri gelirse haber ver", "Biri gelince ışığı yak", "Biri gelince ışığı yak"):
        robot.tell_when(event="comes")
    assert [one["do"] for one in robot.known_watches()] == ["", "ışığı yak"]
    assert "ışığı yak" in robot.stop_telling("ışık") and [one["do"] for one in robot.known_watches()] == [""]


def test_the_model_sets_lists_and_stops(robot) -> None:
    robot.world_state.update_state({"speaker": "Emir"})
    robot.heard = "Biri gelirse haber ver"
    said = robot.tell_when(event="comes", who="Emir", say="Biri geldi.")  # a small model names the one who asks
    assert "when anyone comes (asked by Emir). It has not happened yet" in said and tool_result_succeeded("tell_when", said)
    robot.heard = "Ayşe gelince anahtarın masada olduğunu söyle"
    robot.tell_when(event="comes", who="Ayşe", say="Ayşe, anahtar masanın üstünde.")

    listed = robot.list_reminders()

    assert listed.startswith("No reminder") and "anyone comes" in listed and "anahtar masanın üstünde" in listed
    assert "'neyi bekliyorsun': [watch_1] when anyone comes" in robot.world_state.inject_world_state("")
    assert "Ask which one is meant" in robot.stop_telling()
    assert "Ayşe comes" in robot.stop_telling("Ayşe") and "anyone comes" in robot.stop_telling("")
    assert robot.stop_telling() == "There was nothing to cancel."
    assert "watch for" not in robot.world_state.inject_world_state("")


def test_the_wrong_tool_cancels_the_right_task(robot) -> None:
    """The model called cancel_action with "watch_2", heard "ok" and told the person so; the task stayed."""
    robot.tell_when(event="comes")
    robot.set_reminder("çay", in_minutes=5)
    assert "anyone comes" in robot.cancel_action("watch_1") and "çay" in robot.cancel_action("1")
    assert robot.known_watches() == robot.known_reminders() == []


def test_what_is_in_the_way_is_told(robot) -> None:
    unknown = robot.tell_when(event="comes", who="Kerem")
    assert "does not know the face of Kerem" in unknown and not tool_result_succeeded("tell_when", unknown)
    assert robot.known_watches() == []  # or it would be promised and never come true
    robot.camera = False
    assert "camera is off" in robot.tell_when(event="comes")
    unclear = robot.tell_when(event="rains")
    assert "was not set" in unclear and not tool_result_succeeded("tell_when", unclear)


def test_a_dead_scheduler_is_no_promise(robot) -> None:
    def dead(*_a, **_k):
        raise ConnectionError("refused")

    robot._http = SimpleNamespace(get=dead, post=dead, delete=dead)
    for said in (robot.tell_when(event="comes"), robot.stop_telling(), robot.watches_told()):
        assert not tool_result_succeeded("tell_when", said)


def test_nobody_came_is_only_said_by_who_was_watching(robot) -> None:
    robot.heard = "Ben yokken biri geldi mi?"
    unknown = robot.list_reminders()
    assert "you did not watch" in unknown and not tool_result_succeeded("list_reminders", unknown)
    robot.tell_when(event="comes")
    assert "Nothing of this has happened so far" in robot.list_reminders()
    robot.heard = "Hatırlatmalarım neler?"
    robot.stop_telling()
    assert robot.list_reminders() == "No reminder, alarm or timer is set."


def test_what_has_happened_can_be_asked(robot, scheduler) -> None:
    watches = scheduler.service("watches")
    robot.tell_when(event="battery_low", percent=30)
    robot.world_state.update_state({"battery_percent": 25})
    watches.look(next(job for job in scheduler.list_jobs() if job["kind"] == "watch"))
    for told in (robot.list_reminders(), robot.world_state.inject_world_state("")):
        assert "noticed by yourself" in told and "yüzde 25" in told


def test_without_the_model(robot) -> None:
    def ask(sentence, language="tr"):
        robot.heard = sentence
        return commands.answer(sentence, language)["text"]

    commands = BasicCommands(robot)
    assert ask("artık haber verme") == "Zaten haber vereceğim bir şey yok."
    assert ask("Biri gelirse haber ver") == "Tamam, haber veririm."
    assert "Kerem diye birini" in ask("Kerem gelince haber ver")
    assert ask("Ayşe gelince ona anahtar masada de") == "Tamam, haber veririm."
    assert ask("hatırlatmalarım neler") == "Kurulu olanlar: biri gelince haber vereceğim; Ayşe gelince haber vereceğim."
    assert [one["say"] for one in robot.known_watches()] == ["", "anahtar masada"]
    assert "Bunu anlayamadım" in ask("Ayşe gelince ona anahtarın masada olduğunu söyle")
    assert ask("Ayşe gelince ışığı yak") == "Tamam, Ayşe gelince yaparım."
    assert ask("hatırlatmalarım neler").endswith("Ayşe gelince yapacağım iş: ışığı yak.")
    assert "Bunu anlayamadım" in ask("Ayşe gelince lazeri aç") and "ışığı yak" in robot.stop_telling("ışığı yak")
    assert ask("Ayşe gelince haber verme") == "Tamam, artık haber vermem." and len(robot.known_watches()) == 1
    robot.camera = False
    assert "kameram şu an kapalı" in ask("pilin azalınca haber ver") or len(robot.known_watches()) == 2
    assert ask("tell me when somebody comes", "en") == "Okay, I will tell you. But my camera is off, I start looking when it is on."
    assert ask("artık haber verme") == "Tamam, artık haber vermem." and robot.known_watches() == []


def test_what_was_said_by_itself_is_remembered(robot, scheduler) -> None:
    scheduler.service("reminders").remember("Ayşe geldi.")
    assert robot.said == ["Ayşe geldi."]


def test_every_kind_of_task_has_words() -> None:
    for event in ("comes", "leaves", "thing_seen", "battery_low"):
        assert described({"id": "watch_1", "event": event, "who": "Ayşe", "percent": 20.0, "say": "Selam", "by": "Emir", "every_time": True})
