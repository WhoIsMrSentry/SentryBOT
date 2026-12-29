"""A low battery makes the robot tired, shows on its face and is said once."""
from __future__ import annotations

import time

import pytest

from modules.autonomy.config_loader import load_config
from modules.autonomy.services.brain import AutonomyBrain
from modules.autonomy.services.decision_center import DecisionCenter, Situation


class _Client:
    def __init__(self):
        self.events = []

    def push_interaction_event(self, kind, _data=None):
        self.events.append(kind)


@pytest.fixture
def brain():
    brain = AutonomyBrain.__new__(AutonomyBrain)
    brain.config, brain.state, brain.said, brain.client = load_config(), {}, [], _Client()
    brain.decisions = DecisionCenter(brain.config["decision_center"])
    brain.wake = lambda: None
    brain._say = lambda text, _emotion: brain.said.append(text)
    return brain


def _feel(brain, percent, policy="normal", source="battery"):
    brain.power_changed({"battery_percent": percent, "power_source": source, "power_policy": policy})


def _decide(brain, **situation):
    wish = brain.decisions.decide(brain._battery_wish(), Situation(**situation), time.time())
    if wish is not None:
        brain.decisions.finished(wish, said=wish.act())


def test_it_says_each_stage_once(brain):
    _feel(brain, 60)
    _decide(brain)
    assert not brain.said
    for percent in (20, 19, 18):
        _feel(brain, percent)
        _decide(brain)
    assert brain.said == ["Pilim azaldı, yüzde 20 kaldı. Beni şarja takar mısın?"] and brain.client.events == ["power.low"]
    _feel(brain, 10, "motor_cut")
    _decide(brain)
    _feel(brain, 5, "shutdown")
    _decide(brain)
    assert "Tekerleklerimi durdurdum" in brain.said[1] and "kapanıyorum" in brain.said[2] and len(brain.said) == 3


def test_it_waits_for_a_good_moment_and_does_not_forget(brain):
    _feel(brain, 18)
    _decide(brain, talking=True)
    _decide(brain, quiet=True)
    assert not brain.said
    _decide(brain)
    assert len(brain.said) == 1


def test_only_a_charged_battery_counts_as_fine_again(brain):
    _feel(brain, 20)
    _decide(brain)
    _feel(brain, 24)  # the wheels stopped, the level jumps a little
    assert brain._battery_stage == "low" and brain.client.events == ["power.low"]
    _feel(brain, None, source="adapter")
    assert brain._battery_stage == "" and brain.client.events == ["power.low", "power.fine"]


def test_an_unknown_level_is_neither_low_nor_full(brain):
    _feel(brain, None, source=None, policy=None)
    assert not brain._battery_wish() and not brain.client.events
    _feel(brain, None, "warn", source="dc")  # an unknown pack: the board only knows that its voltage is low
    _decide(brain)
    assert brain.said == ["Pilim azaldı. Beni şarja takar mısın?"]
