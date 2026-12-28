"""The brain wired to its neighbours as the gateway does it: real agent, state store and speech hand-over."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from modules.gateway.services.bootstrap_brain import _wire_brain_neighbours
from modules.system_control.state_manager.services.store import StateStore
from modules.voice.speech.api import router as speech_api


@pytest.fixture
def robot(sim, make_brain, loop_probe):
    brain, store = make_brain(), StateStore()
    speech = SimpleNamespace(last_angle=None, last_angle_ts=0.0)
    probe = loop_probe(brain)
    brain.start()  # the gateway starts the brain before the last neighbours are there
    _wire_brain_neighbours(
        {
            "autonomy": SimpleNamespace(brain=brain),
            "state_manager": store,
            "speech": speech,
            "agent_core": brain.agent,
        }
    )
    assert sim.wait_for(lambda: len(probe.ends) >= 5, 5.0)
    yield SimpleNamespace(brain=brain, store=store, speech=speech, probe=probe)
    speech_api.set_speech_listener(None)


def test_neighbours_are_not_asked_over_http(sim, robot):
    sim.wait_for(lambda: False, 1.0)  # requests already under way when the wiring was done
    sim.hits.clear()
    robot.probe.restart()
    robot.speech.last_angle, robot.speech.last_angle_ts = 40.0, time.time()
    assert sim.wait_for(lambda: robot.brain.state.get("last_sound_time", 0) > 0, 1.0)
    sim.wait_for(lambda: False, 3.0)
    for path in ("/speech/direction", "/speech/last", "/state/get", "/agent/events", "/agent/actions/queue"):
        assert not sim.select(path), path
    assert robot.probe.rate_hz() >= 10.0 and robot.probe.longest_gap_s() < 0.2


def test_stop_word_from_the_microphone_reaches_the_wheels(sim, robot):
    robot.brain.system1_engine.decide("merhaba")
    said_at = time.time()
    speech_api._notify_autonomy("Dur!", "tr", None, said_at)
    stops = lambda: [h for h in sim.esp_commands("drive") if not h.body.get("value")]  # noqa: E731
    assert sim.wait_for(stops, 1.0)
    assert stops()[0].at - said_at < 0.1


def test_a_question_is_answered(sim, robot):
    speech_api._notify_autonomy("Bana kısa bir masal anlat", "tr", None, time.time())
    assert sim.wait_for(sim.spoken, 8.0)
    assert sim.wait_for(lambda: not robot.brain._speech_busy, 8.0)


def test_sleep_mode_starts_at_the_next_beat(sim, robot):
    changed_at = time.time()
    robot.store.set_operational("sleep")
    assert sim.wait_for(lambda: robot.brain.state["is_sleeping"], 1.0)
    assert time.time() - changed_at < 0.35


def test_a_voice_turns_the_ears_before_any_word_is_known(sim, robot):
    robot.speech.last_angle, robot.speech.last_angle_ts = -30.0, time.time()
    assert sim.wait_for(lambda: sim.select("/piservo/reflex"), 2.0)  # the usual reaction to a sound, every 12 s at most
    sim.hits.clear()
    robot.speech.last_angle, robot.speech.last_angle_ts = 45.0, time.time()
    started_at = time.time()
    speech_api._VOICE_LISTENER(True)
    assert robot.brain._person_is_talking()
    assert sim.wait_for(lambda: sim.select("/piservo/reflex"), 1.0)
    assert sim.select("/piservo/reflex")[0].at - started_at < 0.3
    speech_api._VOICE_LISTENER(False)
    assert not robot.brain._person_is_talking()
