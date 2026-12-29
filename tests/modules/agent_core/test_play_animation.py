"""`play_animation` starts a real show, and an action that nobody carries out is refused, not "queued"."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.agent_core.services.action_arbiter import ActionArbiter
from modules.agent_core.services.agent_handlers import register_default_action_handlers
from modules.agent_core.services.tool_progress import tool_result_succeeded
from modules.agent_core.services.tools.hardware_tools import HardwareToolsMixin

DANCING = {"ok": True, "status": "running", "name": "dance_sway", "about": "a swaying dance", "duration_s": 8.6}


class Robot(HardwareToolsMixin):
    def __init__(self, answer=None) -> None:
        self.asked, self.board = [], []
        self.action_arbiter = ActionArbiter()
        client = SimpleNamespace(
            run_animation=lambda name: self.asked.append(name) or answer,
            arduino_request=lambda payload, timeout=1.0: self.board.append(payload) or {"ok": True},
        )
        register_default_action_handlers(
            SimpleNamespace(action_arbiter=self.action_arbiter, autonomy_client=client, _gateway_base_url="http://127.0.0.1:9")
        )


def test_it_dances() -> None:
    robot = Robot(DANCING)
    said = robot.play_animation("Dance")
    assert robot.asked == ["dance"]
    assert "a swaying dance (9 s)" in said and "wheels stay still" in said
    assert tool_result_succeeded("play_animation", said)


def test_without_the_board_only_the_eyes_and_lights_are_promised() -> None:
    said = Robot({**DANCING, "ok": False, "reason": "ESP bridge paused"}).play_animation("dance")
    assert "head does not move" in said and "ESP bridge paused" in said
    assert not tool_result_succeeded("play_animation", said)


def test_no_animation_service() -> None:
    said = Robot(None).play_animation("dance")
    assert said.startswith("Nothing was played") and not tool_result_succeeded("play_animation", said)


def test_asked_twice_in_one_breath_it_plays_once() -> None:
    robot = Robot(DANCING)
    robot.play_animation("trick")
    assert robot.play_animation("trick") == "It plays already." and robot.asked == ["trick"]


@pytest.mark.parametrize("kind", ["backflip", "", "play_song"])
def test_an_action_nobody_carries_out_is_refused(kind) -> None:
    said = Robot(DANCING).queue_action(kind)
    assert "failed" in said and "nothing carries out" in said and "queued" not in said


def test_a_queued_melody_reaches_the_board() -> None:
    robot = Robot()
    assert robot.queue_action("sound", payload={"name": "bb8"}).startswith("Action queued")
    assert (robot.board[0]["cmd"], robot.board[0]["name"]) == ("sound_play", "bb8")
