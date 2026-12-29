"""The voice of the remote server, and what happens when it does not answer."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")

from modules.common import remote_server  # noqa: E402
from modules.voice.speak.services import tts as tts_mod  # noqa: E402
from modules.voice.speak.services.pcm import PCM  # noqa: E402

ENDPOINT = "http://10.0.0.50:8090/tts/synthesize"
SOUND = PCM(data=np.zeros((10, 1), np.float32), samplerate=22050, channels=1)


class Server:
    def __init__(self):
        self.asked, self.away = [], False

    def post(self, url, **request):
        self.asked.append({"url": url, **request})
        if self.away:
            raise ConnectionError("away")
        return SimpleNamespace(content=b"RIFF....WAVE", raise_for_status=lambda: None)


class OwnVoice(tts_mod.PiperBackend):
    said: list = []

    def __init__(self, *_args):
        self.default_voice = "rick"

    def synthesize(self, text, voice_key=None, runtime=None):
        self.said.append((text, voice_key))
        return SOUND


@pytest.fixture
def server(monkeypatch):
    server, OwnVoice.said = Server(), []
    monkeypatch.setattr(tts_mod, "requests", server)
    monkeypatch.setattr(tts_mod, "_wav_bytes_to_pcm", lambda _wav: SOUND)
    monkeypatch.setattr(tts_mod, "PiperBackend", OwnVoice)
    monkeypatch.setattr(remote_server, "_keys", {"http://10.0.0.50:8090": "secret"})
    return server


def speech(**changed) -> tts_mod.TextToSpeech:
    voices = {"rick": {"model_path": "/robot/rick.onnx"}, "glados": {}}
    piper = {"voices": voices, "language_voices": {"tr": "rick", "en": "glados"}, "length_scale": 1.1}
    remote = {"enabled": True, "endpoint": ENDPOINT, "timeout": 15}
    return tts_mod.TextToSpeech({"engine": "piper", "language": "tr", "remote": remote, "piper": piper, **changed})


def test_the_server_gets_the_sentence_the_voice_and_the_key(server):
    assert speech().synthesize("merhaba", {"voice": "glados"}) is not None
    [asked] = server.asked
    assert asked["url"] == ENDPOINT and asked["headers"] == {"Authorization": "Bearer secret"}
    assert asked["json"] == {
        "text": "merhaba", "engine": "piper", "language": "tr", "voice": "glados", "piper": {"length_scale": 1.1},
    }  # nothing about the robot's files


def test_the_robot_speaks_itself_and_does_not_wait_for_every_sentence(server):
    tts, server.away = speech(), True
    for text in ("bir", "iki", "üç"):
        assert tts.synthesize(text) is SOUND
    assert OwnVoice.said == [("bir", "rick"), ("iki", "rick"), ("üç", "rick")] and len(server.asked) == 1
    tts.backend._ask_from, server.away = float("-inf"), False
    tts.synthesize("dört")
    assert len(server.asked) == 2 and len(OwnVoice.said) == 3


def test_another_tempo_is_another_sound(server):
    tts = speech()
    for scale in (1.0, 1.4, 1.0):
        tts.synthesize("tamam", {"piper": {"length_scale": scale}})
    assert [asked["json"]["piper"]["length_scale"] for asked in server.asked] == [1.0, 1.4]


def test_a_copied_voice_names_its_recording(server):
    speech(xtts={"speaker_wav": "emir"}).synthesize("hello", {"engine": "xtts", "language": "en", "speaker_wav": "other"})
    asked = server.asked[0]["json"]
    assert (asked["engine"], asked["language"], asked["speaker_wav"]) == ("xtts", "en", "other") and "voice" not in asked


def test_a_copied_voice_needs_the_server(server):
    tts = speech(engine="xtts", remote={"enabled": False})
    assert not tts.is_available() and server.asked == []
