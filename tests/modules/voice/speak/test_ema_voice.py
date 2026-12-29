"""The EMA voice: what it is given to read, which frame belongs to which word, and how it stands next to Piper."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import threading

import numpy as np
import pytest

from modules.voice.speak.services import ema_model, tts, turkish_reading
from modules.voice.speak.services.ema_model import EmaModel, pieces, sound_inputs, timeline
from modules.voice.speak.services.turkish_reading import SYMBOLS, readable

MODEL = Path(__file__).resolve().parents[4] / "models" / "ema-lightning"

READINGS = {
    "Pilim 12,4 volt, 23°C.": "pilim on iki virgül dört volt, yirmi üç derece.",
    "KVKK uyumu %20 arttı, saat 14:30'da API'ye bağlanıldı.":
        "ka ve ka ka uyumu yüzde yirmi arttı, saat on dört otuzda ey pi ayye bağlanıldı.",
    "Bugün 26.12.2026.": "bugün yirmi altı aralık iki bin yirmi altı.",
    "3. katta, 21. yüzyıl": "üçüncü katta, yirmi birinci yüzyıl",
    "15 GB yer var, %5'i dolu": "on beş gigabayt yer var, yüzde beşi dolu",
    "Saat 09:05, sıcaklık -5 derece": "saat dokuz sıfır beş, sıcaklık eksi beş derece",
    "1.000.000 kişi, 100 lira, 1000 adım": "bir milyon kişi, yüz lira, bin adım",
    "DUR! Hayır, USB'yi takma.": "dur! hayır, yu es biyi takma.",
    "Cevap 4. Başka?": "cevap dört. başka?",
    "İYİ Kİ DOĞDUN! 😄": "iyi ki doğdun!",
    "SentryBOT V5": "sentrybot ve beş",
}


@pytest.fixture(params=["with normalizer-tr", "without it"])
def reader(request, monkeypatch):
    """The Pi has no ready-made normalizer-tr: a sentence has to sound the same without the package."""
    if request.param == "without it":
        monkeypatch.setattr(turkish_reading, "_normalizer", lambda: lambda text: text)
    else:
        pytest.importorskip("normalizer_tr")
    return readable


@pytest.mark.parametrize("written, said", READINGS.items())
def test_reading(reader, written, said):
    assert reader(written) == said


@pytest.mark.parametrize("written", ["Dün 7/24 açıktı @ #3 …", "x² ≈ 5 €", "Zürih’te «güzel» —", "日本 merhaba", "7" * 40])
def test_the_voice_only_gets_what_it_knows(reader, written):
    assert set(reader(written)) <= set(SYMBOLS)


@pytest.mark.parametrize("written", ["", "🎉", "...", "日本"])
def test_nothing_to_say(reader, written):
    assert reader(written) == ""


def test_each_word_keeps_its_letters_and_frames():
    line = timeline("ab cd", np.array([1.0, 1.4, 0.2, 2.0, 2.0], np.float32))
    assert line.word_of_letter.tolist() == [0, 0, 0, 1, 1]  # the space belongs to the word before it
    assert line.first_letter.tolist() == [0, 0, 0, 3, 3]
    assert line.word_of_frame.tolist() == [0, 0, 0, 1, 1, 1, 1]
    assert line.place_in_word.tolist() == pytest.approx([0, 1 / 3, 2 / 3, 0, 0.25, 0.5, 0.75])


def test_a_frame_sees_only_its_own_word_and_its_neighbours():
    durations = np.ones(8, np.float32)
    inputs = sound_inputs(timeline("a b c dd", durations), durations)
    assert inputs["allow"].shape == (1, 8, 8)
    assert inputs["allow"][0, 0].tolist() == [1, 1, 1, 1, 0, 0, 0, 0]
    assert all(value.dtype == np.float32 for value in inputs.values())
    assert (np.diff(inputs["cg"][0]) > 0).all()


def test_long_text_is_cut_where_a_speaker_would_breathe():
    sentence = "bu cümle yaklaşık altmış harf uzunluğunda bir deneme cümlesidir."
    parts = pieces(" ".join([sentence] * 5))
    assert len(parts) == 3 and all(len(text) <= 180 and text.endswith(".") for text, _ in parts)
    assert [pause for _, pause in parts] == [0.25, 0.25, 0.0]
    assert " ".join(text for text, _ in parts).count("deneme") == 5
    assert all(text.endswith(".") for text, _ in pieces(", ".join(["kelime"] * 60)))
    assert "".join(text.rstrip(".") for text, _ in pieces("a" * 400)) == "a" * 400


class FakeSession:
    def __init__(self, path, *_args, **_kwargs):
        self.name = Path(path).stem

    def run(self, _outputs, inputs):
        if self.name == "text":
            letters = inputs["ids"].shape[1]
            return [np.zeros((1, letters, 224), np.float32), np.ones((1, letters), np.float32)]
        if self.name == "sound":
            return [np.zeros((1, inputs["fg"].shape[1], 64), np.float32)]
        return [np.full((1, inputs["z"].shape[2] * 1920), 0.5, np.float32)]


@pytest.fixture
def voice(tmp_path, monkeypatch):
    import onnxruntime

    for name in ema_model.FILES:
        (tmp_path / name).touch()
    monkeypatch.setattr(onnxruntime, "InferenceSession", FakeSession)
    return {"engine": "ema", "model_dir": str(tmp_path)}


def test_speed_and_loudness_are_followed(voice):
    model = EmaModel(SimpleNamespace(volume=1.0), {}, {**voice, "gain": 1.5})
    normal, slow = (model.synthesize("merhaba", runtime=r) for r in ({}, {"length_scale": 2.0}))
    assert (normal.samplerate, normal.channels) == (48000, 1)
    assert normal.data.dtype == np.float32 and normal.data[0] == pytest.approx(0.75)
    assert len(slow.data) == 2 * len(normal.data)
    assert model.synthesize("merhaba", runtime={"volume": 9}).data.max() == 1.0


def test_a_stop_ends_the_sentence_and_nothing_is_not_spoken(voice):
    stop = threading.Event()
    model = EmaModel(SimpleNamespace(volume=1.0), {}, voice, synth_cancel=stop)
    with pytest.raises(ValueError):
        model.synthesize("🎉")
    stop.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        model.synthesize("merhaba")


def test_the_settings_choose_the_voice(voice, monkeypatch):
    made = []
    monkeypatch.setattr(tts, "PersistentPiperModel", lambda *a, **k: made.append("piper") or SimpleNamespace(
        synthesize=lambda text, runtime=None: "piper", model_path="p.onnx", health=dict))
    speaker = tts.TextToSpeech({"tts": {"engine": "piper", "piper": {
        "voice": "tr", "language_voices": {"tr": "ema", "en": "glados"}, "voices": {"tr": {}, "ema": voice, "glados": {}}}}})
    assert speaker.synthesize("Merhaba, bugün nasılsın?", {"language": "tr"}).samplerate == 48000
    assert speaker.synthesize("The weather is very nice today.", {"language": "en"}) == "piper"


def test_missing_files_leave_the_reserve_voice(monkeypatch, tmp_path):
    monkeypatch.setattr(tts, "PersistentPiperModel", lambda *a, **k: SimpleNamespace(
        synthesize=lambda text, runtime=None: "reserve", model_path="p.onnx", health=dict))
    backend = tts.PiperBackend(tts.TTSConfig(), {"voice": "tr", "voices": {"tr": {}, "ema": {"engine": "ema", "model_dir": str(tmp_path)}}})
    assert backend.synthesize("merhaba", voice_key="ema") == "reserve"


@pytest.mark.skipif(not (MODEL / "sound.onnx").is_file(), reason="EMA voice not installed")
def test_the_real_voice_speaks():
    sound = EmaModel(SimpleNamespace(volume=1.0), {}, {"model_dir": str(MODEL)}).synthesize("Merhaba, bugün hava çok güzel.")
    assert 1.0 < len(sound.data) / sound.samplerate < 4.0
    assert 0.02 < float(np.sqrt((sound.data ** 2).mean())) < 0.3
