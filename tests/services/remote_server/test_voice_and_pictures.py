"""What is behind the door besides the brain: the voices and the painter."""
from __future__ import annotations

import io
from types import SimpleNamespace
from unittest.mock import MagicMock
import wave

from fastapi.testclient import TestClient
from PIL import Image
import pytest

np = pytest.importorskip("numpy")

from modules.voice.speak.services.pcm import PCM  # noqa: E402
from services.remote_server import settings as server_settings  # noqa: E402
from services.remote_server.app import create_app  # noqa: E402
from services.remote_server.pictures.comfy_client import ComfyUIClient  # noqa: E402
from services.remote_server.pictures.engine import RemoteImageEngine  # noqa: E402
from services.remote_server.pictures.gpu_coordinator import GpuCoordinator  # noqa: E402
from services.remote_server.pictures.routes import Pictures  # noqa: E402
from services.remote_server.pictures.workflow import infer_aspect_ratio, normalize_aspect_ratio  # noqa: E402
from services.remote_server.voice import Voice  # noqa: E402

SPEECH = {"engine": "xtts", "remote": {"enabled": True, "endpoint": "http://me"},
          "piper": {"voice": "tr", "voices": {"tr": {"model_path": "gone.onnx"}, "rick": {"model_path": __file__}, "ema": {
              "model_path": __file__}, "old": {"engine": "ema", "model_dir": "gone"}}, "language_voices": {"tr": "rick", "de": "tr"}}}


class Speaker:
    def __init__(self, cfg):
        self.cfg, self.said = cfg, []

    def is_available(self):
        return True

    def synthesize(self, text, how):
        if text == "...":
            raise RuntimeError("nothing to say")
        self.said.append((text, how))
        return PCM(data=np.zeros((480, 1), np.float32), samplerate=48000, channels=1)


@pytest.fixture
def voice(tmp_path, monkeypatch):
    monkeypatch.setattr("services.remote_server.voice.TextToSpeech", Speaker)
    settings = server_settings.load({})
    settings["voice"] = {**settings["voice"], "samples_dir": str(tmp_path), "max_sample_mb": 0.001}
    part = Voice(settings, speech=SPEECH)
    return SimpleNamespace(part=part, folder=tmp_path, ask=TestClient(create_app(settings, parts={"voice": part})))


def test_the_robots_voices_speak_there(voice):
    told = {"text": "Merhaba", "voice": "ema", "language": "tr", "piper": {"length_scale": 1.2, "model_path": "/etc/passwd"}}
    answer = voice.ask.post("/tts/synthesize", json=told)
    assert answer.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(answer.content)) as sound:
        assert (sound.getframerate(), sound.getnframes()) == (48000, 480)
    speaker = voice.part.speaker()
    assert speaker.said == [("Merhaba", {"piper": {"length_scale": 1.2}, "language": "tr", "voice": "ema"})]
    assert speaker.cfg["engine"] == "piper" and speaker.cfg["remote"] == {}  # it must not ask itself


def test_only_voices_that_are_here_are_offered(voice):
    assert voice.part.health()["voices"] == ["rick", "ema"]
    piper = voice.part.speaker().cfg["piper"]
    assert (piper["voice"], piper["language_voices"], piper["preload_voices"]) == ("rick", {"tr": "rick"}, ["rick"])


def test_a_server_without_voices_says_so(voice):
    empty = Voice(server_settings.load({}), speech={"piper": {"voices": {"tr": {"model_path": "gone.onnx"}}}})
    ask = TestClient(create_app(server_settings.load({}), parts={"voice": empty}))
    assert ask.post("/tts/synthesize", json={"text": "a"}).status_code == 503 and not empty.health()["ready"]


@pytest.mark.parametrize("told, status", [
    ({"text": ""}, 422), ({"text": "a" * 6000}, 422), ({"text": "a", "voice": "nobody"}, 404), ({"text": "..."}, 503),
    ({"text": "a", "engine": "sh"}, 422), ({"text": "a", "piper": {"length_scale": 90}}, 422),
])
def test_what_cannot_be_said_is_told(voice, told, status):
    assert voice.ask.post("/tts/synthesize", json=told).status_code == status


def test_a_recording_is_kept_only_under_a_plain_name(voice):
    def send(name, sound=b"RIFF\0\0\0\0WAVEfmt "):
        return voice.ask.post("/tts/voices/xtts/upload", files={"file": (name, sound, "audio/wav")}).status_code

    assert [send(name) for name in ("notes.txt", "a b.wav", ".wav", "x..wav")] == [400] * 4
    assert send("evil.wav", b"MZ" + b"\0" * 20) == 400
    assert send("big.wav", b"RIFF\0\0\0\0WAVE" + b"\0" * 2000) == 413
    assert send("emir.wav") == 200 and [path.name for path in voice.folder.iterdir()] == ["emir.wav"]
    assert voice.ask.get("/tts/voices/xtts").json()["voices"][0]["voice_id"] == "emir"


@pytest.mark.parametrize("name", ["../../secret", "nobody", ""])
def test_a_copied_voice_reads_only_its_folder(voice, monkeypatch, name):
    monkeypatch.setattr(type(voice.part._copied), "installed", True)
    said = voice.ask.post("/tts/synthesize", json={"text": "a", "engine": "xtts", "speaker_wav": name})
    assert said.status_code == 404


def test_without_the_package_copied_voices_are_refused(voice, monkeypatch):
    monkeypatch.setattr(type(voice.part._copied), "installed", False)
    assert voice.ask.post("/tts/synthesize", json={"text": "a", "engine": "xtts"}).status_code == 501


def test_the_page_opens_without_a_key_but_does_nothing_without_it(voice):
    settings = {**server_settings.load({}), "token": "k" * 32}
    door = TestClient(create_app(settings, parts={"voice": voice.part}))
    page = door.get("/studio/")
    assert page.status_code == 200 and "script.js" in page.text and "k" * 32 not in page.text
    assert door.get("/tts/voices/piper").status_code == 401
    assert door.get("/studio/..%2Fsettings.py").status_code == 404


# -- the painter ----------------------------------------------------------------------------
def png(width: int = 256, height: int = 144) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (20, 120, 220)).save(out, format="PNG")
    return out.getvalue()


def answer(body: dict) -> SimpleNamespace:
    return SimpleNamespace(status_code=200, text="{}", content=b"{}", json=lambda: body, raise_for_status=lambda: None)


@pytest.mark.parametrize("asked, found", [("16:9", "16:9 (Widescreen)"), ("3:4", "3:4 (Portrait Standard)")])
def test_shapes_have_short_names(asked, found):
    assert normalize_aspect_ratio(asked) == found


def test_the_shape_follows_from_the_screen():
    assert infer_aspect_ratio(None, 800, 480) == "16:9 (Widescreen)"
    assert infer_aspect_ratio(None, 480, 480) == "1:1 (Square)"


def test_the_brain_makes_room_then_the_picture_is_painted():
    happened, ordered = [], []
    settings = server_settings.load({"SENTRYBOT_SERVER_PICTURES_COMFY_POLL_INTERVAL_S": "0.05"})
    cfg = Pictures(settings, engine=MagicMock())._cfg
    comfy, gpu = ComfyUIClient(cfg), GpuCoordinator(cfg)

    def ollama_post(url, json=None, **_kw):
        if url.endswith("/api/chat"):
            happened.append("write the prompt out")
            return answer({"message": {"content": "A cinematic lighthouse in rain."}})
        assert json["keep_alive"] == 0
        happened.append(f"unload {json['model']}")
        return answer({"done": True})

    def comfy_post(url, json=None, **_kw):
        if url.endswith("/prompt"):
            happened.append("paint")
            ordered.append(json["prompt"])
            return answer({"prompt_id": json["prompt_id"], "node_errors": {}})
        happened.append("free")
        return answer({})

    def comfy_get(url, **_kw):
        if "/history/" in url:
            painted = {"status": {"completed": True, "status_str": "success"},
                       "outputs": {"34": {"images": [{"filename": "a.png", "subfolder": "", "type": "output"}]}}}
            return answer({url.rsplit("/", 1)[-1]: painted})
        happened.append("fetch")
        return SimpleNamespace(status_code=200, content=png(), raise_for_status=lambda: None)

    gpu._session.get = lambda *_a, **_kw: answer({"models": [{"name": "sentry:latest"}]})
    gpu._session.post, comfy._session.post, comfy._session.get = ollama_post, comfy_post, comfy_get
    part = Pictures(settings, engine=RemoteImageEngine(cfg, comfy_client=comfy, gpu_coordinator=gpu))
    with TestClient(create_app(settings, parts={"pictures": part})) as ask:
        job = ask.post("/image/generate", json={"prompt": "yağmurlu deniz feneri", "aspect_ratio": "16:9", "wait": True}).json()
        assert job["status"] == "ready" and (job["width"], job["height"]) == (256, 144)
        assert happened == ["write the prompt out", "unload sentry:latest", "paint", "fetch", "free"]
        assert ordered[0]["30"]["inputs"]["prompt"] == job["prompt_used"] == "A cinematic lighthouse in rain."
        small = ask.get(f"/image/jobs/{job['job_id']}/image?max_width=128&max_height=72&format=jpeg")
        assert small.headers["content-type"] == "image/jpeg" and small.headers["X-Image-Width"] == "128"
        assert ask.get("/image/jobs/nothing").status_code == 404
