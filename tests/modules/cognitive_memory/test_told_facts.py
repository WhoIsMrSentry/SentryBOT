"""What a person told the robot stays, whatever is told or seen afterwards."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from modules.agent_core.services.memory import EpisodicMemory
from modules.agent_core.services.memory_consolidator import MemoryConsolidator
from modules.agent_core.services.tools.social_tools import SocialToolsMixin
from modules.cognitive_memory.services import world_memory_rag
from modules.common.persona_scope import DEFAULT_PERSONA_ID


@pytest.fixture
def world(tmp_path, monkeypatch):
    rag = world_memory_rag.WorldMemoryRAG({"db_path": str(tmp_path / "world.sqlite3")})
    monkeypatch.setattr(world_memory_rag, "get_default", lambda *_a: rag)
    yield rag
    rag.close()


@pytest.fixture
def robot(world):
    class Robot(SocialToolsMixin):
        memory = EpisodicMemory(":memory:")
        client = None

    return Robot()


def test_every_fact_about_a_person_is_kept(robot) -> None:
    for fact in ("Ayşe'nin fındığa alerjisi var.", "Ayşe Emir'in kız kardeşi.", "Ayşe Ankara'da oturuyor."):
        robot.remember_fact(fact, "people", "Ayşe")

    found = robot.search_memory("Ayşe hakkında ne biliyorsun?")

    assert all(part in found for part in ("fındığa", "kız kardeşi", "Ankara"))
    assert time.strftime("told %Y-%m-%d") in found


def test_seeing_somebody_does_not_erase_what_was_told(robot, world) -> None:
    robot.remember_fact("Ayşe'nin fındığa alerjisi var.", "people", "Ayşe")
    for summary in ("Ayşe seen nearby, standing in the middle of the room", "Ayşe seen nearby"):
        world.observe({"kind": "people", "name": "Ayşe", "confidence": 1.0, "summary": summary}, source="vision")

    assert "fındığa" in robot.search_memory("Ayşe neye alerjik?")
    assert world.status()["total"] == 2  # one note told, one place seen (the last one)


def test_the_same_words_again_are_the_same_note(robot, world) -> None:
    robot.remember_fact("Ayşe'nin fındığa alerjisi var.", "people", "Ayşe")
    robot.remember_fact("ayşe'nin fındığa alerjisi var", "people", "ayşe")
    assert world.status()["total"] == 1


def test_facts_learnt_from_a_talk_stand_beside_each_other(world) -> None:
    mind = MemoryConsolidator(world_memory=world, llm_client=SimpleNamespace())
    for summary in ("Ali çay sever.", "Ali kahve içmez."):
        mind._keep([{"kind": "people", "name": "Ali", "summary": summary, "confidence": 0.9, "salience": 0.8}], DEFAULT_PERSONA_ID)

    known = mind.get_context_summary("Ali ne içer?")

    assert "çay sever" in known and "kahve içmez" in known and "(told " in known
