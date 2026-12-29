"""The fast decision by meaning: plain talk is never a command, and a clear command names the right tool."""
from __future__ import annotations

import shutil
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from modules.agent_core.services import system1_embed as fast
from modules.agent_core.services.sentence_model import SentenceModel, bare
from modules.agent_core.services.system1_examples import FEELINGS, FELT, SAYINGS, TALK

FOLDER = Path(__file__).resolve().parents[3] / fast.DEFAULT_MODEL
needs_model = pytest.mark.skipif(not (FOLDER / "model.onnx").is_file(), reason="scripts/setup/install_sentence_model.py")


@pytest.fixture(scope="module")
def engine():
    return fast.System1EmbedEngine({"model_path": str(FOLDER)})


def test_no_example_is_there_twice():
    words = Counter(saying.words for saying in SAYINGS)
    assert not [said for said, times in words.items() if times > 1]
    assert FELT <= set(words) and set(fast._ANCHOR_ACTION_HINTS) <= set(words)
    assert sum(saying.part == TALK for saying in SAYINGS) >= len(SAYINGS) / 2  # with little talk, talk becomes a command


def test_every_named_tool_exists():
    from modules.agent_core.services.tools import tool_registry

    source = "".join(path.read_text(encoding="utf-8") for path in Path(tool_registry.__file__).parent.glob("*.py"))
    assert all(f'"name": "{saying.tool}"' in source for saying in SAYINGS if saying.tool)


def test_the_prefix_is_not_part_of_the_sentence():
    assert bare("query: passage: merhaba ") == "merhaba" and bare("saat: üç") == "saat: üç"


def test_the_lead_becomes_the_two_thresholds():
    assert fast._confidence(0.01) == pytest.approx(0.55) and fast._confidence(0.04) == pytest.approx(0.80)
    assert fast._confidence(0.0) < 0.55 and fast._confidence(1.0) == 0.98


def test_without_the_model_there_is_no_decision(tmp_path, caplog):
    engine = fast.System1EmbedEngine({"model_path": str(tmp_path)})
    assert engine.decide("ışığı aç") is None and engine.embed_vector("ışığı aç") is None
    assert "install_sentence_model.py" in caplog.text


def test_a_broken_model_is_no_crash(tmp_path):
    (tmp_path / "model.onnx").write_bytes(b"nonsense")
    assert SentenceModel(tmp_path).load() is False


@needs_model
def test_the_examples_are_kept_for_the_next_start(tmp_path, monkeypatch):
    for name in ("model.onnx", "sentencepiece.bpe.model"):
        shutil.copyfile(FOLDER / name, tmp_path / name)
    monkeypatch.setattr(fast, "SAYINGS", SAYINGS[:3])
    monkeypatch.setattr(fast, "FEELINGS", FEELINGS[:2])
    first = fast.System1EmbedEngine({"model_path": str(tmp_path)})._load
    assert first() and (tmp_path / "anchors_cache.npz").is_file()
    monkeypatch.setattr(SentenceModel, "statements", lambda *_: pytest.fail("worked out again"))
    assert fast.System1EmbedEngine({"model_path": str(tmp_path)})._load()
    monkeypatch.setattr(fast, "SAYINGS", SAYINGS[:4])  # other examples: the kept ones are no longer right
    monkeypatch.setattr(SentenceModel, "statements", lambda _self, texts: np.zeros((len(texts), 384), "float32"))
    changed = fast.System1EmbedEngine({"model_path": str(tmp_path)})
    assert changed._load() and changed._matrix.shape[0] == 4


@needs_model
@pytest.mark.parametrize("said", [
    "kapattım ses geliyor o", "arabanın lastiği patladı", "kitabı yarısına kadar okudum", "hocam bana kızdı",
    "ışık hızı ne kadar", "yüzünü asma bakayım", "ekran kartım bozuldu", "kolum çok ağrıyor", "ses tonun çok hoş",
    "kamera fiyatları çok artmış", "dans kursuna yazıldım", "Türkiye'nin en yüksek dağı hangisi",
])
def test_plain_talk_is_no_command(engine, said):
    decision = engine.decide(said)
    assert decision is None or (decision.target_module == TALK and not decision.is_direct_command)


@needs_model
@pytest.mark.parametrize("said, part, tool", [
    ("başını sola çevir", "arduino_serial", None), ("ayağa kalk bakalım", "arduino_serial", "move_body"),
    ("kulaklarını oynatsana", "arduino_serial", "move_ears"), ("burası çok karanlık oldu", "neopixel", None),
    ("etrafında kimler var", "camera", "ask_vlm_about_scene"), ("duvara çarpacaksın", "emergency_stop", None),
])
def test_a_command_reaches_the_right_part(engine, said, part, tool):
    decision = engine.decide(said)
    assert (decision.target_module, decision.suggested_tool) == (part, tool)


@needs_model
@pytest.mark.parametrize("said", ["sana gösterdiğim şey ne", "bu elimdeki şey ne işe yarıyor", "sağımda ne var", "how many people are here"])
def test_a_question_about_the_view_is_answered_after_a_look(engine, said):
    decision = engine.decide(said)
    assert decision.suggested_tool == "ask_vlm_about_scene" and not decision.is_direct_command  # not "look right" at once


@needs_model
def test_a_feeling_is_noticed_and_a_calm_sentence_is_not(engine):
    assert engine.decide("dedemi kaybettim çok üzgünüm").affective_event == "sadness"
    for calm in ("annemle konuştum iyiymiş", "ışıkları kapatır mısın"):
        decision = engine.decide(calm)
        assert decision is None or decision.affective_event == "neutral"
