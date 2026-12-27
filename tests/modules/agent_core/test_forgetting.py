"""Forgetting against the real memories, in files of their own."""
from __future__ import annotations

import pytest

from modules.agent_core.services import forgetting
from modules.agent_core.services.agent_history import after_forgetting
from modules.agent_core.services.forgetting import forgot_something
from modules.agent_core.services.memory import EpisodicMemory
from modules.agent_core.services.memory_consolidator import MemoryConsolidator
from modules.agent_core.services.tool_progress import tool_result_succeeded
from modules.agent_core.services.tools import forget_tools
from modules.agent_core.services.tools.forget_tools import ForgetToolsMixin
from modules.agent_core.services.tools.social_tools import SocialToolsMixin
from modules.agent_core.services.weather import NoHome, Weather
from modules.cognitive_memory.db import SocialDB
from modules.cognitive_memory.services.chat_rag import ChatRAG
from modules.cognitive_memory.services.relationship_memory import RelationshipMemory
from modules.cognitive_memory.services.world_memory_rag import WorldMemoryRAG
from modules.common.persona_scope import persona_context


@pytest.fixture
def robot(tmp_path, monkeypatch):
    world = WorldMemoryRAG({"db_path": str(tmp_path / "world.sqlite3")})
    talks = ChatRAG({"db_path": str(tmp_path / "talks.sqlite3")})
    social = SocialDB(str(tmp_path / "social.sqlite3"))
    monkeypatch.setattr("modules.agent_core.services.tools.social_tools._get_world_rag", lambda: world)
    monkeypatch.setattr("modules.cognitive_memory.services.chat_rag.get_default", lambda *_: talks)
    monkeypatch.setattr("modules.cognitive_memory.get_default", lambda *_: social)
    monkeypatch.setattr(forget_tools, "_get_world_rag", lambda: world)

    class Robot(ForgetToolsMixin, SocialToolsMixin):
        memory = EpisodicMemory(str(tmp_path / "memory.db"))
        weather = Weather({"home_path": str(tmp_path / "home.json")})

    robot = Robot()
    robot.waiting = MemoryConsolidator(memory=robot.memory, llm_client=object())
    robot.waiting._ensure_worker = lambda: None
    robot.also_forgets = [robot.waiting]
    robot.world, robot.talks, robot.social = world, talks, social
    robot.people = RelationshipMemory({"enabled": True}, social_db=social)
    yield robot
    world.close(), talks.close(), social.close()


def _hear(robot, text: str) -> None:
    """What the robot writes down when Ayşe says something."""
    robot.people.add_chat(name="Ayşe", role="user", text=text)
    robot.talks.ingest(person_id="ayse", role="user", text=text)
    robot.memory.remember("dialogue", f"User: {text} | Bot: Tamam.")
    robot.waiting.consolidate(text, speaker="Ayşe")


def _everything(robot) -> str:
    con = robot.social._conn
    texts = [row[0] for table in ("chat_episodes", "moments") for row in con.execute(f"SELECT text FROM {table}")]
    texts += [row[0] for row in con.execute("SELECT value FROM relationships")]
    texts += [row[0] for row in robot.talks._conn.execute("SELECT text FROM chat_chunks")]
    texts += [row[0] for row in robot.memory._get_conn().execute("SELECT content FROM episodes")]
    texts += [said["text"] for said in robot.waiting._pending_queue]
    return "\n".join([*texts, *robot.world.notes()]).lower()


def test_it_is_gone_everywhere(robot) -> None:
    _hear(robot, "Ben mantıyı çok severim")
    _hear(robot, "Kedimin adı Pamuk")
    robot.remember_fact("En sevdiği yemek mantıdır.", "habits", "Ayşe")
    robot.remember_fact("Kedisinin adı Pamuk.", "people", "Ayşe")
    assert "mantı" in _everything(robot)

    said = robot.forget_fact("mantı")

    assert said.startswith(forgetting.DONE) and "En sevdiği yemek mantıdır." in said
    assert tool_result_succeeded("forget_fact", said)
    left = _everything(robot)
    assert "mantı" not in left and "pamuk" in left
    assert "Pamuk" in robot.search_memory("kedimin adı ne")


def test_it_asks_which_one(robot) -> None:
    robot.remember_fact("Kahveyi sütsüz içer.")
    robot.remember_fact("Kahve makinesi mutfakta.")

    said = robot.forget_fact("kahve")
    assert not tool_result_succeeded("forget_fact", said) and not forgot_something([{"tool": "forget_fact", "result": said}])
    assert len(robot.world.notes()) == 2

    machine = next(line for line in said.splitlines() if "makinesi" in line).split()[1].strip(":")
    said = robot.forget_fact("kahve", which=machine)
    assert "makinesi" in said.splitlines()[0] and "Still known" in said and "sütsüz" in said
    assert [note.rpartition("] ")[2] for note in robot.world.notes()] == ["Kahveyi sütsüz içer."]


def test_all_of_them(robot) -> None:
    robot.remember_fact("Kahveyi sütsüz içer.")
    robot.remember_fact("Kahve makinesi mutfakta.")
    robot.remember_fact("Anahtar çekmecede.")
    robot.forget_fact("kahve", which="ikisini de")
    assert [note.rpartition("] ")[2] for note in robot.world.notes()] == ["Anahtar çekmecede."]


def test_the_better_fit_is_meant(robot) -> None:
    robot.remember_fact("Kahveyi sütsüz içer.")
    robot.remember_fact("Kahve makinesi mutfakta.")
    _hear(robot, "kahve makinesi bozuldu galiba")
    robot.forget_fact("kahveyi sütsüz içtiğim")
    left = _everything(robot)
    assert "sütsüz" not in left and "kahve makinesi mutfakta" in left and "bozuldu" in left


@pytest.mark.parametrize("about", ["her şeyi", "bunu", "", "bunu unut lütfen"])
def test_never_everything(robot, about) -> None:
    robot.remember_fact("Kahveyi sütsüz içer.")
    assert not tool_result_succeeded("forget_fact", robot.forget_fact(about))
    assert len(robot.world.notes()) == 1


def test_nothing_known(robot) -> None:
    robot.remember_fact("Kahveyi sütsüz içer.")
    said = robot.forget_fact("motosiklet")
    assert "nothing was deleted" in said and not forgot_something([{"tool": "forget_fact", "result": said}])


def test_another_persona_keeps_its_notes(robot) -> None:
    with persona_context("glados"):
        robot.remember_fact("Kahveyi sütsüz içer.")
    robot.remember_fact("Kahveyi sütsüz içer.")
    robot.forget_fact("kahve")
    assert not robot.world.notes()
    with persona_context("glados"):
        assert len(robot.world.notes()) == 1 and robot.memory.notes()


def test_a_place_that_does_not_answer_is_told(robot) -> None:
    class Broken:
        def erase(self, _meant):
            raise OSError("locked")

    robot.also_forgets = [Broken()]
    robot.remember_fact("Kahveyi sütsüz içer.")
    said = robot.forget_fact("kahve")
    assert "failed in Broken" in said and not robot.world.notes()


def test_the_home_city(robot, tmp_path) -> None:
    (tmp_path / "home.json").write_text('{"name": "Ankara", "latitude": 1, "longitude": 2}', encoding="utf-8")
    robot.forget_fact("en sevdiğim yemek")
    assert robot.weather.home()["name"] == "Ankara"
    robot.forget_fact("Ankara'da yaşadığım")
    with pytest.raises(NoHome):
        robot.weather.home()


def test_the_name_of_a_person_stays_known(robot) -> None:
    _hear(robot, "Merhaba")
    robot.remember_fact("Ayşe öğretmen.", "people", "Ayşe")
    assert "you cannot delete those" in robot.forget_fact("Ayşe")


def test_the_talk_itself(robot) -> None:
    """The next answer must not know it from the conversation, but "that one too" still works."""
    robot.remember_fact("Kahveyi sütsüz içer.")
    robot.remember_fact("Kahve makinesi mutfakta.")
    robot.forget_fact("kahve sütsüz")
    talk = [
        {"role": "user", "content": "kahveyi sütsüz içerim"},
        {"role": "assistant", "content": "Tamam."},
        {"role": "user", "content": "saat kaç"},
        {"role": "assistant", "content": "On."},
        {"role": "user", "content": "kahveyi sütsüz içtiğimi unut"},
    ]
    left = after_forgetting(talk, robot.erased)
    text = " ".join(message["content"] for message in left)
    assert "sütsüz" not in text and "saat kaç" in text and [message["role"] for message in left[-2:]] == ["user", "assistant"]
