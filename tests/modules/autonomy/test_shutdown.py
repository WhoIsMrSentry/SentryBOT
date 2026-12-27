""" "Hey Mycroft, sistemi kapat": asked for by the user, who said it twice and got a chat instead."""
from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace

import pytest

from modules.autonomy.config_loader import load_config
from modules.autonomy.services.brain_parts import shutdown as shutdown_module
from modules.autonomy.services.brain_parts.shutdown import ShutdownMixin


class _Robot(ShutdownMixin):
    def __init__(self, **changes) -> None:
        self.config = {"shutdown": {**load_config()["shutdown"], **changes}}
        self.done: list[str] = []
        self.client = SimpleNamespace(stop_motion=lambda: self.done.append("wheels stopped"))
        self.talks_for = 0
        self._init_shutdown()
        self.end_program = lambda: self.done.append(f"off while talking: {self.talks_for > 0}")

    def _robot_is_speaking(self) -> bool:
        self.talks_for = max(0, self.talks_for - 1)
        return self.talks_for > 0

    def _speak_with_mood(self, text: str, emotion: str = "", language: str = "") -> None:
        assert text
        self.talks_for = 5
        self.done.append(text)

    def hear(self, *sentences: str, lang: str = "tr") -> list[bool]:
        return [self._handle_shutdown_request(sentence, lang) for sentence in sentences]


ASK = "Kapanayım mı? Beni çağırıp evet dersen kapanırım."


@pytest.mark.parametrize("order", ["sistemi durdur", "yazılımını durdur", "Lütfen sistemi kapat.", "Sentry kendini kapat", "KAPAN"])
@pytest.mark.parametrize("answer", ["evet", "Evet, kapat.", "tamam", "sistemi kapat"])
def test_it_asks_says_goodbye_and_ends(order, answer) -> None:
    robot = _Robot()
    assert robot.hear(order, answer) == [True, True]
    assert robot.done == [ASK, "wheels stopped", "Tamam, kapanıyorum. Görüşürüz!", "off while talking: False"]


@pytest.mark.parametrize("order", ["close the system", "Can you shut down?", "Turn off the system, please.", "power off",
                                   "switch yourself off", "sistemi kapatabilir misin", "kapat sistemi"])
def test_more_ways_to_say_it(order) -> None:
    """ "close the system" went to the model, which said "I am closing the system now" and did nothing."""
    robot = _Robot()
    assert robot.hear(order, "yes", lang="en") == [True, True] and robot.done[-1].startswith("off")


@pytest.mark.parametrize("answer, is_for_me", [("hayır", True), ("Vazgeçtim", True), ("bugün hava nasıl", False)])
def test_anything_but_yes_keeps_it_on(answer, is_for_me) -> None:
    robot = _Robot()
    assert robot.hear("sistemi kapat", answer, "evet") == [True, is_for_me, False]  # the late "yes" is for another question
    assert not any("off" in what for what in robot.done)


@pytest.mark.parametrize("sentence", ["ışıkları kapat", "evet", "tamam", "kapat", "sistemi kapatma", "takip sistemini kapat",
                                      "sistemi kapatmak zor mu", "ekranı kapat", "güneş sistemi", "",
                                      "turn off the lights", "close the door", "can you", "stop", "turn it off"])
def test_other_sentences_are_not_orders_to_turn_off(sentence) -> None:
    robot = _Robot()
    assert robot.hear(sentence) == [False] and not robot.done


def test_a_question_nobody_answered_is_forgotten(monkeypatch) -> None:
    robot = _Robot()
    now = 1000.0
    monkeypatch.setattr(shutdown_module.time, "time", lambda: now)
    robot.hear("sistemi kapat")
    now += 60.0
    assert robot.hear("evet") == [False]


def test_it_can_be_switched_off_and_speaks_english() -> None:
    assert _Robot(enabled=False).hear("sistemi kapat", "evet") == [False, False]
    robot = _Robot()
    robot.hear("shut down", "yes", lang="en")
    assert robot.done[0].startswith("Shall I turn off?") and "Okay, turning off. See you!" in robot.done


def test_the_program_ends_as_with_ctrl_c_from_any_thread() -> None:
    code = (
        "import signal, threading, time\n"
        "from modules.gateway.readiness import end_this_program\n"
        "ended = threading.Event()\n"
        "signal.signal(signal.SIGINT, lambda *_: ended.set())\n"
        "threading.Thread(target=end_this_program).start()\n"
        "end = time.monotonic() + 5\n"
        "while not ended.is_set() and time.monotonic() < end: time.sleep(0.05)\n"
        "print('in order' if ended.is_set() else 'nothing happened')\n"
    )
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0 and "in order" in run.stdout, run.stderr
