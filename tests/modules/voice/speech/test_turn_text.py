"""The words decide how long the robot waits for the rest of the sentence."""
from __future__ import annotations

import pytest

from modules.voice.speech.services.turn_text import sentence_state


@pytest.mark.parametrize(
    "text",
    ["bugün hava nasıl", "ışıkları kapat", "kim bu", "ben de", "bana yardım etmen gerek", "bir grup", "Nereye gidiyorsun?",
     "topu getir", "bugün çok erken", "teşekkür ederim", "durum nedir", "masa", ""],
)
def test_finished_sentences(text):
    assert sentence_state(text, "tr") == "complete"


@pytest.mark.parametrize(
    "text",
    ["yarın hava güzel olursa ve", "bana bir", "oraya gidip", "eve gelince", "okula giderken", "hava güzel olursa",
     "ben geldiğimde", "çünkü", "sen baktıkça", "yürüyerek", "vaktim varsa, ŞEY"],
)
def test_sentences_that_lead_on(text):
    assert sentence_state(text, "tr") == "unfinished"


def test_english_and_unknown_languages():
    assert sentence_state("turn on the", "en-US") == "unfinished"
    assert sentence_state("what is the weather", "en") == "complete"
    assert sentence_state("mach das Licht an", "de") == "complete"


@pytest.mark.parametrize("text", ["dur", "Dur!", "hemen dur", "stop"])
def test_stop_words_are_urgent(text):
    assert sentence_state(text, "tr") == "urgent"
