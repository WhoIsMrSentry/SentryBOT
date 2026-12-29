"""A pretended robot for the tests of both consoles: change its fields and see what the pages and screens show."""
from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest

from modules.arduino_serial.services.last_orders import LastOrders
from modules.runtime_console.story import Story

LEDS = [[0, 0, 0]] * 22 + [[56, 200, 255]]


@pytest.fixture
def sound(monkeypatch):
    """Loudness of the speaker and the microphone."""
    now = SimpleNamespace(voice=None, mic=0.2)
    monkeypatch.setattr("modules.voice.played_sound.played_sound", lambda: SimpleNamespace(loudness=lambda _t: now.voice))
    stats = {"running": True, "last_frame_time": time.time()}
    monkeypatch.setattr("modules.voice.audio_router.get_audio_router",
                        lambda: SimpleNamespace(get_stats=lambda: {**stats, "level": now.mic}))
    return now


@pytest.fixture
def robot(sound):
    orders = LastOrders()
    world = {"distance_front_cm": 84.0, "imu_pitch": 1.5, "imu_roll": -0.5}
    return SimpleNamespace(
        sound=sound, orders=orders, world=world, people=[], story=Story(), stop=SimpleNamespace(value=False),
        link={"enabled": True, "base_url": "http://board", "answers": True},
        speech=SimpleNamespace(ears=SimpleNamespace(called=False, needs_wakeword=True), last_angle=None, last_angle_ts=0.0),
        finder=SimpleNamespace(looking_for=""), follow={"active": False}, brain={"is_sleeping": False},
        eyes={"sleeping": False, "frame_b64": "AAAA", "mood": "happy"},
    )


def started_robot(robot):
    """The parts of a robot at work, as the gateway keeps them."""
    head = SimpleNamespace(min_pan=35, max_pan=145, min_tilt=65, max_tilt=125, position_at=lambda _now: (108.0, 86.0))
    power = {"simulated": False, "backend": "pi5neo", "error": ""}
    return {
        "arduino": SimpleNamespace(esp_bridge_status=lambda: robot.link, last_orders=robot.orders, estop_state=robot.stop,
                                   get_last_rfid=lambda: None),
        "vlm_bridge": SimpleNamespace(head_arbiter=head, object_finder=robot.finder, follow_status=lambda: robot.follow,
                                      soft_gaze=SimpleNamespace(people=lambda _now: robot.people)),
        "agent_core": SimpleNamespace(world_state=SimpleNamespace(get_state=lambda: robot.world),
                                      get_persona_state=lambda: {"display_name": "GLaDOS"}),
        "speech": robot.speech,
        "speak": SimpleNamespace(player=SimpleNamespace(missing=lambda: "")),
        "camera": SimpleNamespace(sees=True, last_error="", status=lambda: {"backend": "imx500"}),
        "neopixel": SimpleNamespace(driver=SimpleNamespace(power_status=lambda: power),
                                    frame_snapshot=lambda: {"leds": LEDS, "power": {"estimated_ma": 312.4}}),
        "oled_faces": SimpleNamespace(status=lambda: {"has_display": True}, frame_snapshot=lambda **_k: robot.eyes),
        "piservo": SimpleNamespace(simulated=False, last_error=None, backend_name="lgpio",
                                   status=lambda: {"left": 50.0, "right": 90.0}),
        "autonomy": SimpleNamespace(brain=SimpleNamespace(state={**robot.brain, "living_needs": {"scores": {"energy": 0.81}}})),
        "state_manager": SimpleNamespace(get=lambda: {"estop": False}),
    }


class ConsoleRobot:
    """What the terminal console talks to: the real live picture and the real orders for the board, without a network."""

    def __init__(self, robot):
        self.robot, self.started = robot, started_robot(robot)
        self.sent, self.calls = [], []  # orders that reached the board, and every other call
        self.answers = {}  # path -> what the robot answers instead of {"ok": True}
        self.up, self.obeys = True, True
        self.started["arduino"].send = lambda payload, **_how: self._board(payload)
        self.started["arduino"].request = lambda payload, **_how: self._board(payload)

    def _board(self, payload):
        self.sent.append(payload)
        if payload["cmd"] in ("estop", "estop_clear") and self.obeys:
            self.robot.stop.value = payload["cmd"] == "estop"
        return {"ok": True}

    async def _stream(self):
        from modules.runtime_console.config_loader import load_config
        from modules.runtime_console.services.stage import StageFeed

        feed = StageFeed(self.started, load_config()["stage"], self.robot.story)
        while self.up:
            yield f"data: {json.dumps(feed.picture())}\n\n".encode()
            await asyncio.sleep(0.03)

    async def __call__(self, request):
        from modules.runtime_console.services.pages import PAGES
        from modules.runtime_console.services.stage import Robot
        from modules.runtime_console.services.web_snapshot import dispatch_hardware_action

        path = request.url.path
        if not self.up:
            raise httpx.ConnectError("nobody there")
        if path == "/runtime_console/stage/stream":
            return httpx.Response(200, content=self._stream())
        body = json.loads(request.content or b"{}")
        if path == "/runtime_console/hardware/action":
            return httpx.Response(200, json=dispatch_hardware_action(self.started, body))
        self.calls.append((request.url.raw_path.decode(), body))
        if path in self.answers:
            return self.answers[path] if isinstance(self.answers[path], httpx.Response) else httpx.Response(200, json=self.answers[path])
        if path.startswith("/runtime_console/page/"):
            return httpx.Response(200, json=PAGES[path.rsplit("/", 1)[1]](Robot(self.started, self.robot.story)))
        return httpx.Response(200, json={"ok": True})


@pytest.fixture
def console_robot(robot):
    return ConsoleRobot(robot)


@pytest.fixture
def console(console_robot, tmp_path, monkeypatch):
    """Makes a terminal console that is joined to the pretended robot; its files are in a folder of the test."""
    from modules.runtime_console import themes
    from modules.runtime_console.tui.robot import RobotLink
    from modules.runtime_console.tui_app import SentryBotApp

    monkeypatch.setattr(themes, "CONFIG_PATH", tmp_path / "theme.txt")

    def make(address="http://127.0.0.1:1", **how):
        app = SentryBotApp(root=tmp_path, **{"run_robot": False, "profile": "pc-test", **how})
        app.link = RobotLink(address, transport=httpx.MockTransport(console_robot))
        return app

    return make


async def until(pilot, true, seconds=4.0):
    """Lets the console work until something is true; a test that waits in vain fails here."""
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never came true"
        await pilot.pause(0.03)
