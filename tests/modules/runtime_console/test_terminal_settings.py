"""The screen Ayarlar of the terminal console: what is changed there reaches the robot first and then its file."""
from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
import yaml
from textual.widgets import Select

from modules.common.yaml_values import save_values, value_at, with_value
from modules.runtime_console.tui.settings import choices

from .conftest import until

ROOT = Path(__file__).resolve().parents[3]
AGENT = """# the robot
speak:
  tts:
    volume: 1.0   # as recorded
    piper:
      voice: tr
      language_voices:            # who speaks what
        tr: ema
        en: glados
      voices:
        ema: {engine: ema, model_dir: voices/ema}
        rick: {model_path: voices/rick.onnx}
        tr: {model_path: voices/tr.onnx}
        glados: {model_path: voices/glados.onnx}
speech:
  wakeword_required: true
agent:
  spoken_answer: {sentences: 3, max_words: 60, long_max_words: 250}
ollama_service:
  persona: {dir: personas, default: "glados"}
"""


@pytest.fixture
def home(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "agent.yaml").write_text(AGENT, encoding="utf-8")
    (tmp_path / "voices" / "ema").mkdir(parents=True)
    for name in ("tr", "glados"):
        (tmp_path / "voices" / f"{name}.onnx").touch()
    for name in ("glados", "sentry"):
        (tmp_path / "personas" / name).mkdir(parents=True)
        (tmp_path / "personas" / name / "persona.txt").touch()
    return tmp_path


def test_one_value_changes_and_every_other_letter_stays():
    after = with_value(AGENT, "speak.tts.piper.language_voices.tr", "rick")
    assert after == AGENT.replace("tr: ema\n", "tr: rick\n")
    assert with_value(AGENT, "speak.tts.volume", 0.6) == AGENT.replace("1.0   #", "0.6   #")
    assert with_value(AGENT, "agent.spoken_answer.max_words", 130) == AGENT.replace("60", "130")
    assert with_value(AGENT, "ollama_service.persona.default", "true") == AGENT.replace('"glados"', "'true'")


def test_what_is_not_a_single_value_is_left_alone():
    for place, error in (("speak.tts.nothing", KeyError), ("speak.tts.piper", ValueError)):
        with pytest.raises(error):
            with_value(AGENT, place, 1)
    with pytest.raises(ValueError):  # another place borrows the value, so it would change as well
        with_value("a: &x 1\nb: {<<: {c: 2}, d: *x}\n", "a", 5)


def test_a_file_that_cannot_be_changed_stays_whole(home):
    file = home / "config" / "agent.yaml"
    with pytest.raises(KeyError):
        save_values(file, {"speak.tts.volume": 0.5, "speak.nothing": 1})
    assert file.read_text(encoding="utf-8") == AGENT and [one.name for one in file.parent.iterdir()] == ["agent.yaml"]
    file.write_bytes(AGENT.replace("\n", "\r\n").encode())
    save_values(file, {"speak.tts.volume": 0.5})
    assert file.read_bytes() == AGENT.replace("1.0   #", "0.5   #").replace("\n", "\r\n").encode()


def test_only_voices_that_are_there_and_speak_turkish_are_offered(home):
    offered = choices(yaml.safe_load(AGENT), home)
    assert [choice.name for choice in offered["voice"]] == ["EMA", "Dfki"]  # Rick has no file here, GLaDOS speaks English
    assert [choice.name for choice in offered["persona"]] == ["glados", "sentry"]


def test_every_place_is_in_the_real_settings_file():
    text = (ROOT / "config" / "agent.yaml").read_text(encoding="utf-8")
    cfg = yaml.safe_load(text)
    for name, offered in choices(cfg, ROOT).items():
        for choice in offered if name not in ("language", "detail", "theme") else ():
            for place, value in choice.values.items():
                assert value_at(cfg, place) is not None, place
                assert value_at(yaml.safe_load(with_value(text, place, value)), place) == value


# --- on the screen -----------------------------------------------------------------------------------------------------


def changing(console, console_robot, home, name, index, *, link_up=True, address="http://127.0.0.1:1", answer=None):
    """Chooses one entry on the screen; gives the calls to the robot, the file and what was said about it."""
    console_robot.up = link_up
    console_robot.answers["/config/runtime/list"] = {"keys": [{"module": "speak", "name": "tts.volume", "value": 0.8}]}
    persona = {"active": "glados", "language": "tr", "all": [{"id": "glados", "name": "GLaDOS"}, {"id": "sentry", "name": "Sentry"}]}
    console_robot.answers["/runtime_console/page/hafiza"] = {"persona": persona}
    console_robot.answers.update(answer or {})
    app, told = console(address), []

    async def work():
        async with app.run_test(size=(170, 48)) as pilot:
            await until(pilot, lambda: app.link.open is link_up)
            await pilot.press("4")
            box = app.query_one(f"#set-{name}", Select)
            await until(pilot, lambda: box.value != Select.NULL)
            before = {row: app.query_one(f"#set-{row}", Select).value for row in ("volume", "persona", "voice")}
            console_robot.calls.clear()
            box.value = index
            await until(pilot, lambda: bool(app._notifications))
            told.extend(notice.message for notice in app._notifications)
            await pilot.pause(0.1)
            return before, box.value

    before, after = asyncio.run(work())
    sent = [body for path, body in console_robot.calls if path in ("/config/runtime/set", "/agent/persona/select")]
    return sent, (home / "config" / "agent.yaml").read_text(encoding="utf-8"), told, before, after


def test_the_running_robot_changes_at_once_and_remembers_it(console, console_robot, home):
    sent, text, told, before, _ = changing(console, console_robot, home, "voice", 1)
    assert sent == [{"key": "speak.tts.piper.language_voices.tr", "value": "tr", "actor": "terminal"}]
    assert text == AGENT.replace("tr: ema\n", "tr: tr\n") and told == ["Konuşma sesi: Dfki."]
    assert before["volume"] == 1  # as the robot says it, not as the file does


def test_a_length_is_three_numbers(console, console_robot, home):
    sent, text, _, _, _ = changing(console, console_robot, home, "length", 1)
    assert [one["value"] for one in sent] == [6, 130, 250]
    assert "{sentences: 6, max_words: 130, long_max_words: 250}" in text


def test_what_the_robot_refuses_is_not_written_down(console, console_robot, home):
    no = {"/config/runtime/set": {"ok": False, "error": "apply_failed", "exception": "Uyandırma sözü modülü çalışmıyor."}}
    _, text, told, _, after = changing(console, console_robot, home, "wake", 1, answer=no)
    assert text == AGENT and told == ["Uyandırma sözü modülü çalışmıyor."] and after == 0


def test_without_the_robot_the_file_keeps_it_for_later(console, console_robot, home):
    sent, text, told, _, _ = changing(console, console_robot, home, "volume", 4, link_up=False)
    assert not sent and "volume: 0.2   #" in text and told == ["Ses düzeyi: %20. Robot açılınca geçerli olur."]


def test_the_file_of_a_robot_elsewhere_is_not_this_one(console, console_robot, home):
    sent, text, told, _, _ = changing(console, console_robot, home, "volume", 3, address="http://robot.lan:8080")
    assert len(sent) == 1 and text == AGENT and "eski değerine döner" in told[0]


def test_persona_and_language_go_to_the_brain(console, console_robot, home):
    sent, text, _, before, _ = changing(console, console_robot, home, "persona", 1)
    assert sent == [{"name": "sentry"}] and "default: sentry" in text and before["persona"] == 0
    (home / "config" / "agent.yaml").write_text(AGENT, encoding="utf-8")
    sent, text, _, _, _ = changing(console, console_robot, home, "language", 2)
    assert sent == [{"name": "glados", "response_language": "en"}] and text == AGENT


def test_a_broken_file_is_said_and_not_overwritten(console, console_robot, home):
    file = home / "config" / "agent.yaml"
    app = console()

    async def work():
        async with app.run_test(size=(170, 48)) as pilot:
            await until(pilot, lambda: app.link.open)
            await pilot.press("4")
            box = app.query_one("#set-volume", Select)
            await until(pilot, lambda: box.value != Select.NULL)
            file.write_text("a: [", encoding="utf-8")
            box.value = 2
            await until(pilot, lambda: any("kaydedilemedi" in notice.message for notice in app._notifications))

    asyncio.run(work())
    assert file.read_text(encoding="utf-8") == "a: ["


def test_the_real_routes_answer_the_console_as_it_expects():
    """The same calls against the real setting routes instead of the pretended robot."""
    from fastapi import FastAPI

    from modules.runtime_console.tui.robot import RobotError, RobotLink
    from modules.system_control.config_center.api.runtime import get_runtime_router
    from modules.system_control.config_center.services.runtime_registry import RuntimeConfigRegistry

    registry = RuntimeConfigRegistry(social_db=object())
    registry.register("speech", "wakeword_required", type="bool", default=False, apply_fn=lambda _needed: 1 / 0)
    registry.register("speak", "tts.volume", type="float", default=1.0, minimum=0.05, maximum=1.5)
    web = FastAPI()
    web.include_router(get_runtime_router(registry), prefix="/config")

    async def work():
        link = RobotLink("http://robot.test", transport=httpx.ASGITransport(app=web))
        await link.call("/config/runtime/set", {"key": "speak.tts.volume", "value": 0.4, "actor": "terminal"})
        with pytest.raises(RobotError, match="division by zero"):
            await link.call("/config/runtime/set", {"key": "speech.wakeword_required", "value": True})
        await link.close()

    asyncio.run(work())
    assert registry.get_value("speak", "tts.volume") == 0.4
