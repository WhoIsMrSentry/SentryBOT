"""The live picture of the robot for the first page of the web console."""
from __future__ import annotations

import json
import logging
from pathlib import Path
import re
import time
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from modules.arduino_serial.contract import build_drive_cmd, build_fan_cmd, build_track_cmd
from modules.runtime_console.api.router import get_router
from modules.runtime_console.config_loader import load_config
from modules.runtime_console.services import stage as mod

from .conftest import LEDS, started_robot

PARTS = {"brows", "eyes", "camera", "pi", "rfid", "sonar", "lasers", "ears", "pan", "tilt", "ir", "board", "fan", "lcd", "tracks"}


def _feed(robot, started=None):
    return mod.StageFeed(started_robot(robot) if started is None else started, load_config()["stage"], robot.story)


def test_the_first_picture_is_whole(robot):
    picture = _feed(robot).picture()
    assert (picture["pan"], picture["tilt"], picture["earL"], picture["earR"]) == (-18.0, 4.0, 40.0, 0.0)
    assert (picture["pitch"], picture["sonar"], picture["mic"], picture["leds"]) == (1.5, 84.0, 0.2, LEDS)
    assert picture["eyes"] == "AAAA" and picture["state"] == "bosta" and picture["word"] == "Boşta"
    assert picture["control"]["pan"] == [-55.0, 55.0] and picture["control"]["drive"]["ttl_ms"] == 500
    assert set(picture["slow"]["parts"]) == PARTS and picture["slow"]["board"] is picture["slow"]["camera"] is True
    assert picture["slow"]["needs"] == [{"name": "Enerji", "value": 0.81}]
    json.dumps(picture)


def test_after_that_only_what_is_different(robot):
    feed, now = _feed(robot), time.time()
    feed.picture(now)
    assert set(feed.picture(now + 0.1)) == {"at"}
    robot.sound.mic = 0.6
    assert set(feed.picture(now + 0.2)) == {"at", "mic"}
    later = feed.picture(now + 1.3)  # the loudness is part of the slow line of the ears too
    assert set(later) == {"at", "slow"} and later["slow"]["lines"]["duyma"]["busy"] == 0.6


def test_what_was_said_arrives_once(robot):
    robot.story.feed("autonomy.vocal", logging.INFO, "Heard: Saat kaç?", time.time(), "t1")
    feed = _feed(robot)
    assert [event["you"] for event in feed.picture()["story"]] == ["Saat kaç?"]
    assert "story" not in feed.picture()
    assert [event["you"] for event in _feed(robot).picture()["story"]] == ["Saat kaç?"]  # another page gets it as well


def _asks(robot):
    robot.story.feed("autonomy.vocal", logging.INFO, "Heard: Anahtarım nerede?", time.time(), "t1")


def _drives(robot, value=600, turn=0):
    robot.orders.note(build_drive_cmd(value, turn=turn))


@pytest.mark.parametrize(("happens", "state", "line"), [
    (lambda r: None, "bosta", "Adının söylenmesini bekliyor."),
    (lambda r: setattr(r.speech.ears, "called", True), "dinliyor", "Sizi dinliyor."),
    (_asks, "dusunuyor", "“Anahtarım nerede?”"),
    (lambda r: setattr(r.sound, "voice", 0.4), "konusuyor", "Ses çalıyor."),
    (lambda r: setattr(r.finder, "looking_for", "anahtar"), "ariyor", "Aranan: anahtar. Başını çevirip bakıyor."),
    (_drives, "yuruyor", "İleri gidiyor, önü 84 cm boş."),
    (lambda r: _drives(r, -600), "yuruyor", "Geri gidiyor, önü 84 cm boş."),
    (lambda r: _drives(r, 0, 300), "yuruyor", "Dönüyor, önü 84 cm boş."),
    (lambda r: r.brain.update(is_sleeping=True), "uyuyor", "Dinleniyor. Adını söyleyince uyanır."),
    (lambda r: r.people.append({"name": "Deniz", "pan": 100.0, "tilt": 90.0}), "bakiyor", "Karşısında: Deniz."),
    (lambda r: (r.people.append({"name": "", "pan": 100.0, "tilt": 90.0}), r.follow.update(active=True)),
     "takip", "Karşısında 1 kişi var."),
    (lambda r: (setattr(r.sound, "voice", 0.4), setattr(r.stop, "value", True)), "dur", "Motorlar ve servolar kapalı."),
])
def test_what_it_does_now(robot, happens, state, line):
    happens(robot)
    picture = _feed(robot).picture()
    assert (picture["state"], picture["line"]) == (state, line)
    assert picture["module"] in picture["modules"]


def test_a_show_has_its_name(robot):
    started = {**started_robot(robot), "animate": SimpleNamespace(status=lambda: {"title": "Hapşırıyor"})}
    picture = _feed(robot, started).picture()
    assert (picture["state"], picture["word"], picture["line"]) == ("oynuyor", "Gösteri yapıyor", "Hapşırıyor.")


def test_left_is_left(robot):
    robot.people.append({"name": "", "pan": 60.0, "tilt": 90.0})
    robot.speech.last_angle, robot.speech.last_angle_ts = 24.0, time.time()
    robot.orders.note(build_drive_cmd(0, turn=500))
    picture = _feed(robot).picture()
    assert (picture["people"][0]["at"], picture["heard"], picture["turn"]) == (30.0, -24.0, -0.5)


def test_without_a_board_it_shows_where_it_wanted_to_look(robot):
    robot.link["answers"] = False
    robot.orders.note(build_track_cmd(head_pan=60, head_tilt=90))
    picture = _feed(robot).picture()
    assert (picture["pan"], picture["tilt"]) == (30.0, 0.0)
    slow = picture["slow"]
    assert slow["board"] is False and slow["lines"]["hareket"] == {"text": "kart bağlı değil", "busy": 0.0, "trouble": True}
    assert slow["parts"]["board"]["ok"] is slow["parts"]["lasers"]["ok"] is False


def test_what_a_person_chose_for_the_face_is_told(robot):
    assert _feed(robot).picture()["slow"]["asked"] == {"lights": False, "eyes": None, "mood": "happy"}
    started = started_robot(robot)
    started["neopixel"].companion_status = lambda: {"asked_for": True, "centre": 6}
    robot.eyes["asked"] = {"left": "happy", "right": "angry"}
    picture = _feed(robot, started).picture()
    assert picture["slow"]["asked"] == {"lights": True, "eyes": {"left": "happy", "right": "angry"}, "mood": "happy"}
    assert picture["control"]["centre"] == 6


def test_every_face_of_the_robot_has_a_turkish_name():
    from modules.visual_output.oled_faces.services.eyes.moods import MOODS

    assert not set(MOODS) - set(mod.MOODS)


def test_an_empty_robot_invents_nothing(robot):
    picture = _feed(robot, {}).picture()
    unknown = ("pan", "tilt", "earL", "earR", "pitch", "roll", "sonar", "voice", "mic", "heard", "lcd", "leds", "eyes")
    assert {name: picture[name] for name in unknown} == dict.fromkeys(unknown)
    parts = picture["slow"]["parts"]
    assert not any(part["ok"] for name, part in parts.items() if name != "pi")
    assert parts["ears"]["value"] == "veri yok" and parts["pan"]["value"] == "kart yok"
    assert picture["slow"]["needs"] == []


def test_the_parts_say_what_they_do(robot):
    robot.orders.note({"cmd": "laser", "on": True, "both": True})
    robot.orders.note({"cmd": "lcd", "l1": "Merhaba"})
    parts = _feed(robot).picture()["slow"]["parts"]
    said = {name: parts[name]["value"] for name in ("brows", "eyes", "camera", "sonar", "lasers", "ears", "pan", "lcd", "tracks")}
    assert said == {"brows": "yanıyor", "eyes": "mutlu", "camera": "açık", "sonar": "84 cm", "lasers": "yanıyor",
                    "ears": "40° ve 0°", "pan": "-18°", "lcd": "Merhaba", "tracks": "duruyor"}
    assert parts["brows"]["detail"] == "yaklaşık 312 mA"
    assert (parts["rfid"]["card"], parts["ir"]["key"], parts["fan"]["value"]) == (None, None, "kendi ayarında")


@pytest.mark.parametrize(("answer", "known"), [
    ({"authorized": True}, "yes"), ({"authorized": False, "reason": "unauthorized"}, "no"),
    ({"authorized": False, "reason": "no_allowed_uids"}, "none"),
])
def test_a_card_and_a_key_of_the_remote_are_told(robot, answer, known):
    started = started_robot(robot)
    started["arduino"].get_last_rfid = lambda: {"uid": "04A1", "seen_at": 1000.0, "age_s": 5.0}
    started["arduino"].authorize_rfid = lambda _uid: answer
    started["arduino"].get_last_ir = lambda: {"key": "UP", "seen_at": 1001.0}
    parts = _feed(robot, started).picture()["slow"]["parts"]
    assert parts["rfid"] == {"value": "kart okundu", "ok": True, "card": {"uid": "04A1", "at": 1000.0, "known": known}}
    assert parts["ir"]["key"] == {"name": "UP", "at": 1001.0}


@pytest.mark.parametrize(("order", "value", "chosen"), [
    (build_fan_cmd(auto=True), "otomatik", "auto"), (build_fan_cmd(duty=0), "kapalı", "0"), (build_fan_cmd(duty=50), "%50", "50"),
])
def test_the_fan_says_what_was_chosen(robot, order, value, chosen):
    robot.orders.note(order)
    robot.world = {**robot.world, "battery_percent": 42, "body_temp_c": 33.6}
    parts = _feed(robot).picture()["slow"]["parts"]
    assert (parts["board"]["detail"], parts["fan"]["detail"]) == ("pil %42", "içerisi en çok 34 °C")
    robot.world = {**robot.world, "battery_percent": None, "power_source": "adapter", "body_temp_c": None}
    parts = _feed(robot).picture()["slow"]["parts"]
    assert (parts["board"]["detail"], parts["fan"]["detail"]) == ("prize takılı", "")
    fan = parts["fan"]
    assert (fan["value"], fan["set"]) == (value, chosen)


def test_every_part_on_the_page_has_a_value():
    """The page lists the parts itself (parts.js), and puts its dots only on parts of that list (spots.js)."""
    pages = Path(mod.__file__).parents[1] / "web" / "js"
    listed = set(re.findall(r'\{ key: "(\w+)"', (pages / "parts.js").read_text(encoding="utf-8")))
    dotted = set(re.findall(r'key: "(\w+)"', (pages / "spots.js").read_text(encoding="utf-8")))
    assert listed == PARTS and dotted < listed


@pytest.mark.parametrize(("error", "words"), [
    ("ModuleNotFoundError: No module named 'lgpio'", "sürücüsü bu bilgisayarda yok (lgpio)"),
    ("[Errno 2] No such file or directory: '/dev/i2c-1'", "bağlantısı bu bilgisayarda yok (/dev/i2c-1)"),
])
def test_a_missing_driver_is_named_in_plain_words(robot, error, words):
    started = started_robot(robot)
    started["piservo"] = SimpleNamespace(simulated=True, simulated_because=error,
                                         last_error=None, status=lambda: {"left": 90, "right": 90})
    ears = _feed(robot, started).picture()["slow"]["parts"]["ears"]
    assert ears["ok"] is False and ears["why"] == words


def test_the_brain_is_not_called_ready_without_its_model(robot):
    robot.story.feed("autonomy.vocal", 30, "No answer from the model, giving an offline reply.", time.time())
    brain = _feed(robot).picture()["slow"]["lines"]["beyin"]
    assert brain["trouble"] is True and brain["text"] == "modele ulaşılamıyor"


def test_sleeping_eyes_are_dark(robot):
    robot.eyes["sleeping"] = True
    assert _feed(robot).picture()["eyes"] is None


# --- over the network ------------------------------------------------------------------------------------------------


@pytest.fixture
def client(robot):
    app = FastAPI()
    app.include_router(get_router(started_robot(robot)))
    return TestClient(app)


def test_the_picture_and_the_live_stream(client):
    assert client.get("/runtime_console/stage").json()["state"] == "bosta"
    answer = client.get("/runtime_console/stage/stream?max_frames=3")
    assert answer.headers["content-type"].startswith("text/event-stream")
    first, *rest = [json.loads(line[6:]) for line in answer.text.splitlines() if line.startswith("data: ")]
    assert "modules" in first and len(rest) == 2 and all("modules" not in picture for picture in rest)


def test_a_console_key_protects_both(client, monkeypatch):
    monkeypatch.setenv("SENTRYBOT_RUNTIME_CONSOLE_TOKEN", "key-of-this-test")
    for path in ("/runtime_console/stage", "/runtime_console/stage/stream?max_frames=1"):
        assert client.get(path).status_code == 401
        assert client.get(path, params={"token": "key-of-this-test", "max_frames": 1}).status_code == 200


def test_an_open_page_does_not_hold_up_the_shutdown(robot):
    import signal
    import threading
    import urllib.request

    import uvicorn

    from modules.gateway import readiness
    from scripts.run_robot import RobotServer

    app = FastAPI()
    app.include_router(get_router(started_robot(robot)))
    server = RobotServer(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    server.install_signal_handlers = lambda: None
    running = threading.Thread(target=server.run, daemon=True)
    try:
        running.start()
        deadline = time.time() + 10
        while not server.started and time.time() < deadline:
            time.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/runtime_console/stage/stream", timeout=5) as page:
            assert page.readline().startswith(b"data: ")
            asked = time.time()
            server.handle_exit(signal.SIGINT, None)
            running.join(4)
        assert not running.is_alive() and time.time() - asked < 2.0
    finally:
        server.should_exit = server.force_exit = True
        readiness.mark_gateway_idle()
