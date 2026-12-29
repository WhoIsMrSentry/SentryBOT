"""Finding memories by meaning: every row counts, and vectors of another model are made again."""
from __future__ import annotations

import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest

from modules.ai_provider.services.persona_rag import PersonaRAG
from modules.cognitive_memory.services import embedding_hook
from modules.cognitive_memory.services.chat_rag import ChatRAG
from modules.cognitive_memory.services.world_memory_rag import WorldMemoryRAG

MEANINGS = {"köpe": 0, "evcil": 0, "pamuk": 0, "kahve": 1, "içecek": 1, "sınav": 2}


def meaning(text: str) -> np.ndarray:
    """Stands in for the model: words of one topic point the same way."""
    vector = np.full(4, 0.05, dtype="float32")
    for word, axis in MEANINGS.items():
        vector[axis] += word in text.lower()
    return vector


class Model:
    """A model whose vectors differ from those of every other one."""

    enabled = True

    def __init__(self, name: str = "first", turn: int = 0) -> None:
        self.asked: list[str] = []
        self.model = SimpleNamespace(is_there=True, name=name)
        self.embed_vector = lambda text: (self.asked.append(text), np.roll(meaning(text), turn))[1]


@pytest.fixture
def use(monkeypatch):
    from modules.agent_core.services.system1_embed import System1EmbedEngine

    def _use(model):
        monkeypatch.setattr(System1EmbedEngine, "get_instance", classmethod(lambda cls, cfg=None: model))
        return model

    return _use


def until(condition) -> bool:
    end = time.monotonic() + 5.0
    while not condition() and time.monotonic() < end:
        time.sleep(0.01)
    return condition()


def _world(path):
    return WorldMemoryRAG({"db_path": str(path / "world.sqlite3")})


def _keep(memory, summary, name="bilgi", **more):
    memory.observe({"kind": "preferences", "name": name, "summary": summary, "told": True, **more})


def test_a_note_is_found_by_meaning_among_many_more_important_ones(tmp_path, use):
    use(Model())
    memory = _world(tmp_path)
    _keep(memory, "Pamuk beyaz bir köpek", salience=0.1)
    for index in range(120):
        _keep(memory, f"Önemli not {index}", name=f"önemli {index}", salience=1.0)
    assert memory.recall("evcil hayvanım kimdi", limit=3)["items"][0]["summary"] == "Pamuk beyaz bir köpek"


def test_an_old_talk_is_found_by_meaning(tmp_path, use):
    use(Model())
    talks = ChatRAG({"db_path": str(tmp_path / "chat.sqlite3")})
    embedding_hook.hook_embedding_provider(talks)
    talks.ingest(person_id="1", role="user", text="Pamuk dün hastaydı", ts=time.time() - 90 * 86400)
    for index in range(80):
        talks.ingest(person_id="1", role="user", text=f"Boş söz {index}")
    assert talks.recall("evcil hayvanım nasıldı", person_id="1", limit=3)[0]["text"] == "Pamuk dün hastaydı"
    assert not [hit for hit in talks.recall("evcil hayvanım", person_id="2", limit=3) if "Pamuk" in hit["text"]]


def test_a_full_sentence_is_compared_without_a_label(tmp_path, use):
    model = use(Model())
    memory = _world(tmp_path)
    _keep(memory, "Kullanıcı kahveyi şekersiz içer", name="kahve_tercihi")
    _keep(memory, "masanın üstünde", name="anahtar")
    assert [text for text in model.asked if text.startswith("passage")] == [
        "passage: Kullanıcı kahveyi şekersiz içer", "passage: anahtar: masanın üstünde",
    ]


def _stores(path):
    world, talks, stories = _world(path), ChatRAG({"db_path": str(path / "chat.sqlite3")}), PersonaRAG(path / "sentry")
    embedding_hook.hook_embedding_provider(talks)
    return world, talks, stories


def _vectors(store, table):
    return [row[0] for row in store._conn.execute(f"SELECT embedding FROM {table} ORDER BY rowid")]


def test_vectors_of_another_model_are_made_again(tmp_path, use):
    use(Model("first"))
    world, talks, stories = _stores(tmp_path)
    _keep(world, "Pamuk beyaz bir köpek")
    talks.ingest(person_id="1", role="user", text="kahve sevmem")
    stories.knowledge_dir.mkdir(parents=True, exist_ok=True)
    (stories.knowledge_dir / "a.md").write_text("# Pamuk\n\nPamuk bir köpek olarak doğdu ve büyüdü.\n", encoding="utf-8")
    stories.ingest(fetch_urls=False)
    tables = ("memories", "chat_chunks", "lore_chunks")
    assert until(lambda: all(_vectors(stories, "lore_chunks")))
    before = [_vectors(store, table) for store, table in zip((world, talks, stories), tables)]
    assert all(before) and all(vector for kept in before for vector in kept)
    for store in (world, talks, stories):
        store.close()

    use(Model("second", turn=1))
    again = _stores(tmp_path)
    for store, table, old in zip(again, tables, before):
        assert until(lambda store=store, table=table: all(_vectors(store, table)))
        assert all(new != was for new, was in zip(_vectors(store, table), old))
    assert again[0].recall("evcil hayvanım", limit=1)["items"][0]["semantic"] > 0.5


def test_the_same_model_keeps_its_vectors(tmp_path, use):
    use(Model())
    world = _world(tmp_path)
    _keep(world, "Pamuk beyaz bir köpek")
    world.close()
    model = use(Model())
    assert all(_vectors(_world(tmp_path), "memories")) and not model.asked


def test_without_the_model_words_still_count(tmp_path, use):
    model = use(Model())
    model.model.is_there = False
    memory = _world(tmp_path)
    _keep(memory, "Pamuk beyaz bir köpek")
    _keep(memory, "kahve sevmem", name="kahve")
    assert memory.recall("köpek nerede", limit=1)["items"][0]["summary"] == "Pamuk beyaz bir köpek"
    assert _vectors(memory, "memories") == [None, None]


def test_a_memory_that_closes_while_vectors_are_made_is_no_error(tmp_path, use, caplog):
    use(Model())
    memory = _world(tmp_path)
    memory.close()
    memory._vectors._fill_all()
    assert not [record for record in caplog.records if record.levelname in ("WARNING", "ERROR")]


def test_the_program_can_end_while_vectors_are_made(tmp_path):
    program = """
import sqlite3, sys, threading, time
from modules.cognitive_memory.services.vectors import Vectors
con = sqlite3.connect(sys.argv[1], check_same_thread=False); con.row_factory = sqlite3.Row
con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, text TEXT, embedding BLOB, embed_state INTEGER DEFAULT 0)")
con.executemany("INSERT INTO t (text) VALUES (?)", [("a",)] * 500)
vectors = Vectors(con, threading.RLock(), "t", lambda row: row["text"])
vectors.embed = lambda text: time.sleep(0.02) or [1.0]
starter = threading.Thread(target=vectors.fill_beside, daemon=True)  # as in the robot, where such a thread starts it
starter.start(); starter.join(); assert not vectors._filling.daemon
"""
    began = time.monotonic()
    ended = subprocess.run([sys.executable, "-c", program, str(tmp_path / "t.sqlite3")], capture_output=True, text=True, timeout=30)
    assert ended.returncode == 0 and not ended.stderr
    made = sqlite3.connect(tmp_path / "t.sqlite3").execute("SELECT sum(embed_state) FROM t").fetchone()[0]
    assert made < 100 and time.monotonic() - began < 9  # all of them would take ten seconds
