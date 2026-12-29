"""The owner asked what the robot knows about them, and it read out its own old "I know nothing" as the answer."""
from __future__ import annotations

import pytest

from modules.agent_core.services.memory import EpisodicMemory
from modules.agent_core.services.tools import social_tools
from modules.agent_core.services.worth_recalling import says_something, subject_words

KNEW = "User: sahibini araştır | Bot: Deniz bir yapımcı, işlerini GitHub üzerinde paylaşıyor. Kitabını bulamadım."


@pytest.mark.parametrize(
    "dialogue, kept",
    [
        (KNEW, True),  # not everything was found, but it begins with an answer
        ("User: Deniz kim | Bot: Hafızamda Deniz hakkında bir bilgi bulunmuyor.", False),
        ("User: internette araştır | Bot: Aramaya çalıştım ama şu an bir sonuç alamadım. Başka?", False),
        ("User: tekrar | Bot: Üzgünüm, web araması şu anda hala çalışmıyor.", False),
        ("User: who am I | Bot: I don't have any information about you.", False),
        ("User: hafızana bak | Bot: Hafızamda birkaç şey var. Anahtar çekmecede.", False),
        ("User: lütfen kendini tanıt | Bot: Merhaba, ben SentryBOT.", False),
        ("User: merhaba | Bot: ", False),
        ("[objects:anahtar] Anahtar çekmecede.", True),
    ],
)
def test_only_answers_that_say_something_are_read_again(dialogue, kept):
    assert says_something(dialogue) is kept


@pytest.mark.parametrize(
    "question, subject",
    [
        ("Deniz hakkında ne biliyorsun", ["deniz"]),
        ("hafızamdaki her şey", []),
        ("veri tabanına bak", []),
        ("anahtarım nerede", ["anahtarım"]),
        ("what do you know about chess", ["chess"]),
    ],
)
def test_the_subject_of_a_question(question, subject):
    assert subject_words(question) == subject


def test_the_answer_found_this_morning_beats_ten_times_i_do_not_know():
    memory = EpisodicMemory(":memory:")
    memory.remember("dialogue", KNEW)
    for _ in range(10):
        memory.remember("dialogue", "User: Deniz hakkında ne biliyorsun | Bot: Hafızamda Deniz hakkında bilgi yok.")
    memory.remember("dialogue", "User: Semih doğrudur | Bot: Bunu duymak güzel. Başka ne hakkında konuşalım?")
    assert [hit["content"] for hit in memory.search_memory("Deniz hakkında ne biliyorsun")] == [KNEW]


def test_the_same_question_is_one_memory():
    memory = EpisodicMemory(":memory:")
    for colour in ("mavi", "yeşil"):
        memory.remember("dialogue", f"User: ışıklar ne renk | Bot: Işıklar {colour}.")
    assert [hit["content"][-6:] for hit in memory.search_memory("ışıklar")] == ["yeşil."]


class _Rag:
    cfg = {"recall_min_score": 0.5}

    def __init__(self, items):
        self.items, self.asked = items, []

    def recall(self, query, limit=4):
        self.asked.append(query)
        return self.items


def test_a_fact_about_something_else_stays_out(monkeypatch):
    facts = _Rag({"items": [
        {"kind": "objects", "name": "anahtar", "summary": "Anahtar çekmecede.", "rank_score": 0.38},
        {"kind": "preference", "name": "yemek", "summary": "Deniz mantıyı seviyor.", "rank_score": 0.7},
    ]})
    said = _Rag([{"role": "user", "text": "satranç severim", "score": 0.31}])
    monkeypatch.setattr(social_tools, "_get_world_rag", lambda: facts)
    monkeypatch.setattr("modules.cognitive_memory.services.chat_rag.get_default", lambda: said)
    tools = social_tools.SocialToolsMixin()
    found = tools.search_memory("Deniz en çok hangi yemeği sever")
    assert "mantıyı" in found and "çekmecede" not in found and "satranç" not in found
    everything = tools.search_memory("hafızana bak")
    assert facts.asked[-1] == "" and all(word in everything for word in ("mantıyı", "çekmecede", "satranç"))
