"""The whole chain in real time: sound at the microphone, ears, face, question to the LLM, first spoken words."""
from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any, Dict, Iterator

from fastapi import FastAPI
import numpy as np
import pytest

from modules.gateway.services.bootstrap_brain import _wire_brain_neighbours
from modules.system_control.state_manager.services.store import StateStore
from modules.voice.speech.api import router as speech_api
from modules.voice.speech.xSpeechService import SpeechService

FRAME, FRAME_S = 480, 0.03
RECOGNITION_S = 0.4


class _Microphone:
    """Quiet, a sentence of 1.5 s, quiet; remembers when each part began."""

    cfg = SimpleNamespace(channels=1, dtype="int16")

    def __init__(self) -> None:
        self.began: Dict[str, float] = {}

    def stream(self, stop_event: Any = None) -> Iterator[bytes]:
        started, played = time.time(), 0
        for part, seconds, level in (("quiet", 0.6, 0.0), ("voice", 1.5, 2300.0), ("answer", 4.0, 0.0)):
            self.began[part] = time.time()
            for _ in range(int(seconds / FRAME_S)):
                played += 1
                time.sleep(max(0.0, started + played * FRAME_S - time.time()))
                yield (np.sin(np.arange(FRAME) * 0.07) * level).astype("<i2").tobytes()


@pytest.fixture
def robot(sim, make_brain):
    brain, service, mic = make_brain(), SpeechService(), _Microphone()
    brain.start()
    service.ears.needs_wakeword = False
    service.stt_status = lambda: {"available": True}
    service._audio_router = SimpleNamespace(get_capture=lambda: mic)
    service._direction = None
    recognizer = service.recognizer
    recognizer._ensure_model = lambda: None
    recognizer._vad_cfg = {**recognizer._vad_cfg, "engine": "energy"}  # the test voice is only a tone
    recognizer.recognize_pcm = lambda _pcm: time.sleep(RECOGNITION_S) or ("Bana kısa bir masal anlat", "tr")
    FastAPI().include_router(speech_api.get_router(service, sim.base_url))
    _wire_brain_neighbours(
        {
            "autonomy": SimpleNamespace(brain=brain),
            "state_manager": StateStore(),
            "speech": service,
            "agent_core": brain.agent,
        }
    )
    sim.wait_for(lambda: False, 0.5)
    sim.hits.clear()
    yield SimpleNamespace(service=service, mic=mic)
    speech_api.set_speech_listener(None)


def test_the_robot_reacts_while_listening_and_answers_soon_after(sim, robot):
    robot.service.start()  # returns when the microphone ends
    began = robot.mic.began
    ears = sim.select("/piservo/reflex")
    shown = [h for h in sim.select("/interactions/event") if h.body.get("type") == "speech.user_started"]
    asked = [h for h in sim.select("/api/chat") if h.body.get("stream") and h.body.get("tools")]
    voiced = sim.select("/speak/say_stream")
    assert ears and ears[0].at - began["voice"] < 0.5
    assert shown and shown[0].at - began["voice"] < 0.5
    assert len(asked) == 1 and asked[0].at - began["answer"] < 1.3
    assert voiced and voiced[0].at - began["answer"] < 1.6
