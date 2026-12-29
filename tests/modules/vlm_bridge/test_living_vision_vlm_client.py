"""The answer of the camera model is read whatever is written around it."""
from __future__ import annotations

import pytest

from modules.vlm_bridge.services.vision_client import parse_answer


@pytest.mark.parametrize("text", [
    '{"summary": "oda", "objects": []}',
    'Sonuc:\n```json\n{"summary":"oda","objects":[]}\n```',
    'Gördüğüm: {"summary": "oda", "objects": []} hepsi bu.',
    '{"summary": "oda", "objects": ["masa", "san',  # cut off in the middle
])
def test_the_summary_is_found(text):
    answer = parse_answer(text)
    assert answer["summary"] == "oda"
    assert answer["raw_text"] == text.strip()


def test_plain_words_stay_plain_words():
    assert parse_answer(" Bir masa. ") == {"raw_text": "Bir masa."}
