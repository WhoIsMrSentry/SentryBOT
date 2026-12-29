"""Which notes go to the model with a question, and what it finds about the talk itself."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.agent_core.config_loader import load_config
from modules.agent_core.services.agent_history import EARLIER, AgentHistoryMixin
from modules.agent_core.services.memory_consolidator import MemoryConsolidator
from modules.agent_core.services.tools.social_tools import SocialToolsMixin
from modules.cognitive_memory.services import world_memory_rag


@pytest.fixture
def world(tmp_path, monkeypatch):
    rag = world_memory_rag.WorldMemoryRAG({"db_path": str(tmp_path / "world.sqlite3")})
    monkeypatch.setattr(world_memory_rag, "get_default", lambda *_a: rag)
    yield rag
    rag.close()


def _told(world, *sentences: str) -> None:
    for sentence in sentences:
        world.observe({"kind": "observation", "name": sentence[:20], "summary": sentence, "told": True}, source="test")


def _mind(world, fits: int = 1) -> MemoryConsolidator:
    settings = load_config()["agent"]["memory"]
    mind = MemoryConsolidator(world_memory=world, llm_client=SimpleNamespace())
    mind.keep_in_mind(settings["always"], settings["always_items"])
    mind.recall_items = fits
    return mind


@pytest.mark.parametrize("note", [
    "Emir yükseklikten korkar.", "Emir fıstığa alerjisi olduğunu söyledi.", "Emir'in doğum günü 14 Mayıs.",
    "Ayşe'nin şeker hastalığı var.", "Emir vejetaryen.", "Emir is allergic to nuts.",
])
def test_an_important_note_goes_with_every_question(world, note) -> None:
    _told(world, note, "Emir çay sever.", "Emir çayı akşam içer.")

    known = _mind(world).get_context_summary("Çay sever miyim?")

    assert known.count(note) == 1 and "çay" in known
    assert known.index("Never forget") < known.index(note) < known.index("notes that may fit")


def test_an_ordinary_note_only_goes_when_it_fits(world) -> None:
    _told(world, "Emir'in arabası lacivert.", "Emir çay sever.")
    known = _mind(world).get_context_summary("Çay sever miyim?")
    assert "çay sever" in known and "lacivert" not in known and "Never forget" not in known


def test_the_newest_important_notes_are_enough(world) -> None:
    _told(world, *(f"Emir {thing} korkar." for thing in ("yılandan", "sudan", "karanlıktan", "örümcekten", "asansörden", "köpekten")))
    mind = _mind(world)
    assert mind.get_context_summary("Merhaba").count("korkar") <= mind.always_items + mind.recall_items


def test_what_the_robot_saw_by_itself_is_not_an_important_note(world) -> None:
    world.observe({"kind": "people", "name": "Emir", "summary": "Emir korkuyor gibi duruyor."}, source="vision")
    assert "Never forget" not in _mind(world).get_context_summary("Merhaba")


def test_the_model_is_told_whose_notes_these_are(world) -> None:
    _told(world, "Emir'in doğum günü 14 Mayıs.", "Emir çay sever.")
    mind = _mind(world)
    assert mind.get_context_summary("Ne zaman doğdum?", "Emir").count("Emir is the person you talk to") == 1
    assert "is the person you talk to" not in mind.get_context_summary("Ne zaman doğdum?")


@pytest.fixture
def robot(world):
    class Robot(SocialToolsMixin):
        memory = client = None

    talk = AgentHistoryMixin()
    talk.chat_history = [
        {"role": EARLIER, "content": "Konusu robotlar için güç kartı."},
        {"role": "user", "content": "Hocam Ayşe Hanım çok soru sorar."},
        {"role": "assistant", "content": "Hocanın adı güzelmiş."},
        {"role": "user", "content": "[The door opened.]", "event": True},
        {"role": "user", "content": "Hocamın adı neydi?"},
    ]
    tools = Robot()
    tools.said_in_this_talk = talk.told_in_this_talk
    tools.heard = "Hocamın adı neydi?"
    return tools


def test_the_memory_search_also_finds_what_was_said_a_moment_ago(robot) -> None:
    found = robot.search_memory("hocanın adı")
    assert "[said in this talk] Hocam Ayşe Hanım çok soru sorar." in found
    assert "neydi" not in found and "güzelmiş" not in found


def test_what_has_left_the_talk_is_found_too(robot) -> None:
    robot.heard = "Kartın konusu neydi?"
    assert "güç kartı" in robot.search_memory("konu")


def test_nothing_is_invented_when_the_talk_does_not_say_it(robot) -> None:
    robot.heard = "En sevdiğim takım hangisi?"
    assert "said in this talk" not in robot.search_memory("favori takım")
