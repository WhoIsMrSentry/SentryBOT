from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from modules.voice.speak.config_loader import _resolve_piper_paths
from modules.voice.speak.services.lang_detect import (
    detect_text_language,
    piper_voice_for_language,
    resolve_speak_language,
)
from modules.voice.speak.services.tts import PCM, DummyBackend, TextToSpeech, PersistentPiperModel, TTSConfig, PiperBackend

def test_resolve_piper_voice_entry(monkeypatch) -> None:
    class DummyPiperVoice:
        @classmethod
        def load(cls, *args, **kwargs):
            return cls()
    monkeypatch.setattr("modules.voice.speak.services.tts.Path.is_file", lambda self: True)
    monkeypatch.setattr("modules.voice.speak.services.tts._load_piper_api", lambda: (DummyPiperVoice, None))
    cfg = {
        "voice": "glados",
        "model_path": "data/piper_models/tr_TR-dfki-medium/tr_TR-dfki-medium.onnx",
        "voices": {
            "glados": {
                "model_path": "data/piper_models/en-glados-medium/glados_piper_medium.onnx",
                "config_path": "data/piper_models/en-glados-medium/glados_piper_medium.onnx.json",
            },
        },
    }
    model = PersistentPiperModel(TTSConfig(), cfg, cfg["voices"]["glados"])
    assert model.model_path.endswith("glados_piper_medium.onnx")


def test_resolve_piper_paths_expands_repo_relative() -> None:
    piper = _resolve_piper_paths(
        {
            "model_path": "data/piper_models/tr_TR-dfki-medium/tr_TR-dfki-medium.onnx",
            "voices": {
                "tr": {
                    "model_path": "data/piper_models/tr_TR-dfki-medium/tr_TR-dfki-medium.onnx",
                },
            },
        }
    )
    assert Path(piper["model_path"]).is_absolute()
    assert Path(piper["voices"]["tr"]["model_path"]).is_absolute()


def test_detect_english_question() -> None:
    assert detect_text_language("What is the weather today?") == "en"


def test_detect_turkish_text() -> None:
    assert detect_text_language("Bugün hava nasıl?") == "tr"


def test_resolve_speak_language_prefers_spoken_text_over_stt_hint() -> None:
    lang = resolve_speak_language(
        "The answer is forty-two.",
        explicit="tr",
        default="tr",
        prefer_text=True,
    )
    assert lang == "en"


def test_piper_voice_for_language_maps_en_to_glados() -> None:
    piper_cfg = {
        "voice": "tr",
        "language_voices": {"tr": "tr", "en": "glados"},
        "voices": {"tr": {}, "glados": {}},
    }
    assert piper_voice_for_language("en", piper_cfg) == "glados"
    assert piper_voice_for_language("tr", piper_cfg) == "tr"


def test_text_to_speech_piper_picks_english_voice_key() -> None:
    tts = TextToSpeech(
        {
            "engine": "piper",
            "language": "tr",
            "piper": {
                "voice": "tr",
                "auto_language": True,
                "prefer_text_language": True,
                "language_voices": {"tr": "tr", "en": "glados"},
                "model_path": "data/piper_models/tr_TR-dfki-medium/tr_TR-dfki-medium.onnx",
                "voices": {
                    "tr": {"model_path": "data/piper_models/tr_TR-dfki-medium/tr_TR-dfki-medium.onnx"},
                    "glados": {"model_path": "data/piper_models/en-glados-medium/glados_piper_medium.onnx"},
                },
            },
        }
    )
    if not isinstance(tts.backend, PiperBackend):
        return
    voice = tts._resolve_piper_voice("Hello, how can I help you?", tts._base_cfg, {"language": "tr"})
    assert voice == "glados"


def test_english_intro_with_contractions_and_cognates_keeps_en_voice() -> None:
    sample = "I'm Sentry, a companion robot created by Emir HAMURCU."
    assert detect_text_language(sample, default="__unknown__") == "en"
    assert resolve_speak_language(sample, explicit="en", prefer_text=True) == "en"
    assert resolve_speak_language("Emir HAMURCU", explicit="en", prefer_text=True) == "en"
    assert detect_text_language("Merhaba, ben robotum ve Emir ile konuşuyorum.") == "tr"


def test_without_the_owners_voice_the_reserve_speaks(monkeypatch) -> None:
    """The voice the owner trained is not in the repository. The other one steps in, looked for only once."""
    asked = []

    class Model:
        def __init__(self, _cfg, _piper, entry, **_kw):
            self.model_path = entry["model_path"]
            asked.append(self.model_path)
            if self.model_path not in have:
                raise RuntimeError("piper model not found")

        def synthesize(self, _text, runtime=None):
            return self

    monkeypatch.setattr("modules.voice.speak.services.tts.PersistentPiperModel", Model)
    cfg = {"voice": "tr", "language_voices": {"tr": "rick"},
           "voices": {"tr": {"model_path": "tr.onnx"}, "rick": {"model_path": "rick.onnx"}}}
    have = {"tr.onnx"}
    backend = PiperBackend(TTSConfig(), cfg)
    assert backend.synthesize("bir", "rick") is backend.synthesize("iki", "rick") is backend.synthesize("üç")
    assert asked == ["rick.onnx", "tr.onnx"]

    asked.clear()
    have = {"tr.onnx", "rick.onnx"}
    PiperBackend(TTSConfig(), cfg).synthesize("bir", "rick")
    assert asked == ["rick.onnx"]  # the reserve takes no memory while it is not needed

    have = {"rick.onnx"}
    only_rick = PiperBackend(TTSConfig(), cfg)
    assert only_rick.synthesize("dört", "tr") is only_rick.synthesize("beş", "rick")


def test_piper_missing_model_falls_back_to_dummy(monkeypatch) -> None:
    monkeypatch.setenv("SENTRYBOT_ALLOW_TEST_TTS", "1")
    tts = TextToSpeech({
        "engine": "piper",
        "allow_dummy_fallback": True,
        "piper": {
            "model_path": "data/piper_models/__missing__/model.onnx",
        },
    })
    assert isinstance(tts.backend, DummyBackend)


@pytest.fixture
def speaker(monkeypatch):
    """Three voices without their models; the files of one are missing."""
    read = []

    class Model:
        def __init__(self, _cfg, _piper, entry, **_kw):
            self.model_path = entry["model_path"]
            read.append(self.model_path)
            if self.model_path == "gone.onnx":
                raise RuntimeError("piper model not found")

        def synthesize(self, _text, runtime=None):
            loud = float((runtime or {}).get("volume", 1.0))
            return PCM(data=np.full(160, 0.5 * loud, dtype=np.float32), samplerate=16000, channels=1)

        def health(self):
            return {}

    monkeypatch.setattr("modules.voice.speak.services.tts.PersistentPiperModel", Model)
    voices = {name: {"model_path": f"{name}.onnx"} for name in ("tr", "fettah", "glados", "gone")}
    tts = TextToSpeech({"engine": "piper", "language": "tr", "piper": {
        "voice": "tr", "auto_language": True, "language_voices": {"tr": "fettah", "en": "glados"}, "voices": voices}})
    return tts, read


def test_the_voices_that_will_speak_are_loaded_at_the_start(speaker):
    assert speaker[1] == ["fettah.onnx", "glados.onnx"]


def test_another_voice_speaks_from_the_next_sentence_on(speaker):
    tts, read = speaker
    assert tts._resolve_piper_voice("Merhaba, nasılsın?", tts._base_cfg, {"language": "tr"}) == "fettah"
    tts.use_voice("tr", "tr")
    assert read[-1] == "tr.onnx"  # read now and not while somebody waits for an answer
    assert tts._resolve_piper_voice("Merhaba, nasılsın?", tts._base_cfg, {"language": "tr"}) == "tr"
    assert tts._resolve_piper_voice("Hello, how are you?", tts._base_cfg, {"language": "en"}) == "glados"


@pytest.mark.parametrize("voice", ["gone", "nobody"])
def test_a_voice_that_is_not_there_is_refused_and_the_old_one_stays(speaker, voice):
    tts, _ = speaker
    with pytest.raises(ValueError):
        tts.use_voice("tr", voice)
    assert tts._resolve_piper_voice("Merhaba, nasılsın?", tts._base_cfg, {"language": "tr"}) == "fettah"


def test_the_loudness_changes_the_same_sentence_too(speaker):
    tts, _ = speaker
    before = float(np.abs(tts.synthesize("Merhaba").data).max())
    tts.set_volume(0.5)
    assert float(np.abs(tts.synthesize("Merhaba").data).max()) == pytest.approx(before / 2, rel=0.05)
