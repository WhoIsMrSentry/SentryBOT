"""'Make the lights red' said by a person is an order: it may wait, but it is not thrown away."""

from __future__ import annotations

from types import SimpleNamespace

from modules.agent_core.services import agent_handlers
from modules.agent_core.services.tools.hardware_tools import HardwareToolsMixin
from modules.autonomy.services.client_parts.client_lights import ClientLightsMixin


class _Client(ClientLightsMixin):
    urls = {"neopixel": "http://robot/neopixel", "interactions": "http://robot/interactions"}

    def __init__(self):
        self.sent = []
        self._expression_arbiter = SimpleNamespace(claim_lights=lambda *_a, **_k: True)

    def _post(self, service, path, payload=None, **_kwargs):
        self.sent.append((service, path, payload))
        return {"ok": True}


def _ask(effect, color=None):
    client, handlers, queued = _Client(), {}, {}
    agent_handlers.register_default_action_handlers(SimpleNamespace(
        autonomy_client=client, expression_arbiter=client._expression_arbiter, speech_arbiter=None,
        safety_filter=None, progress_manager=None,
        action_arbiter=SimpleNamespace(register_handler=lambda name, fn: handlers.update({name: fn})),
    ))
    tools = SimpleNamespace(queue_action=lambda _name, payload, **_k: queued.update(payload) or "Action queued")
    HardwareToolsMixin.set_lights(tools, effect, color)
    handlers["lights"](SimpleNamespace(payload=queued, source="tool", priority=60))
    return client.sent


def test_a_colour_reaches_the_lights_as_an_order():
    [(service, path, payload)] = _ask("SOLID", [220, 0, 0])
    assert (service, path) == ("neopixel", "/animate")
    assert payload["order"] is True and (payload["r"], payload["g"], payload["b"]) == (220, 0, 0)


def test_an_effect_without_a_colour_too():
    [(service, path, payload)] = _ask("COMET")
    assert (service, path, payload["name"], payload["order"]) == ("neopixel", "/animate", "COMET", True)


def test_the_robots_own_moods_are_no_orders():
    client = _Client()
    client.set_neopixel("PULSE", color=[1, 2, 3])
    assert "order" not in client.sent[0][2]
