"""What a person changes often can be changed while the robot runs; each key is called like its place in agent.yaml."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from modules.agent_core.services.spoken_answer import SpokenAnswer
from modules.gateway.services.bootstrap_config import _register_speaking_keys
from modules.system_control.config_center.services.runtime_registry import RuntimeConfigRegistry
from modules.voice.speech.services.ears import Ears


class Speaker:
    _base_cfg = {"volume": 1.0, "piper": {"voice": "tr", "language_voices": {"tr": "ema"}}}

    def __init__(self):
        self.did = []

    def use_voice(self, language, voice):
        self.did.append((language, voice))

    def set_volume(self, volume):
        self.did.append(volume)


@pytest.fixture
def robot():
    parts = {
        "speak": SimpleNamespace(tts=Speaker()), "speech": SimpleNamespace(ears=Ears(needs_wakeword=False)),
        "wakeword": SimpleNamespace(listening=False),
        "agent_core": SimpleNamespace(spoken_answer=SpokenAnswer({"sentences": 3, "max_words": 60, "long_max_words": 250})),
    }
    registry = RuntimeConfigRegistry(social_db=object())
    _register_speaking_keys(registry, parts)
    return parts, registry


def test_every_key_has_its_place_in_the_settings_file(robot):
    cfg = yaml.safe_load((Path(__file__).resolve().parents[3] / "config" / "agent.yaml").read_text(encoding="utf-8"))
    keys = robot[1].list_keys()
    assert len(keys) == 6
    for key in keys:
        place = cfg
        for part in f"{key['module']}.{key['name']}".split("."):
            place = place[part]


def test_voice_and_loudness(robot):
    parts, registry = robot
    assert registry.get_value("speak", "tts.piper.language_voices.tr") == "ema"
    assert registry.set("speak", "tts.piper.language_voices.tr", "rick")["ok"] and registry.set("speak", "tts.volume", 0.4)["ok"]
    assert parts["speak"].tts.did == [("tr", "rick"), 0.4]
    assert not registry.set("speak", "tts.volume", 9)["ok"]


def test_a_robot_that_would_never_hear_again_refuses(robot):
    parts, registry = robot
    refused = registry.set("speech", "wakeword_required", True)
    assert refused["ok"] is False and "duymazdı" in refused["exception"] and parts["speech"].ears.needs_wakeword is False
    parts["wakeword"].listening = True
    assert registry.set("speech", "wakeword_required", True)["ok"] and parts["speech"].ears.needs_wakeword is True


def test_the_length_of_a_spoken_answer(robot):
    parts, registry = robot
    answer = parts["agent_core"].spoken_answer
    for name, value in (("sentences", 6), ("max_words", 130)):
        assert registry.set("agent", f"spoken_answer.{name}", value)["ok"]
    assert "one to 6 short sentences" in answer.rule() and answer._cfg == {"sentences": 6, "max_words": 130, "long_max_words": 250}
    registry.set("agent", "spoken_answer.sentences", 0)
    assert answer.rule() == ""


def test_parts_that_are_missing_bring_no_keys():
    registry = RuntimeConfigRegistry(social_db=object())
    _register_speaking_keys(registry, {"speak": SimpleNamespace(tts=object())})
    assert registry.list_keys() == []
