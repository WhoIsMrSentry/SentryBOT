"""Tests for dialogue fact consolidation."""

from __future__ import annotations

import json
import threading
import time

import pytest

from modules.agent_core.services.memory_consolidator import MemoryConsolidator
from modules.common.model_queue import ModelQueue


class _FakeMemory:
    def __init__(self):
        self.stored = []

    def remember(self, event_type, content, importance=1):
        self.stored.append((event_type, content, importance))


def test_extract_name_fact_turkish_and_english():
    c = MemoryConsolidator()
    assert "user name is Emir" in c.extract_facts("User: benim adim Emir | Bot: selam")
    assert "user name is Sarah" in c.extract_facts("my name is Sarah")


def test_extract_pet_and_location():
    c = MemoryConsolidator()
    assert "user has a pet named Max" in c.extract_facts("my dog is Max")
    assert "user lives in Izmir" in c.extract_facts("i live in Izmir")


def test_consolidate_stores_high_importance_facts():
    mem = _FakeMemory()
    c = MemoryConsolidator(memory=mem)
    facts = c.consolidate("User: benim adim Emir | Bot: merhaba")
    assert facts == ["user name is Emir"]
    assert mem.stored and mem.stored[0][0] == "fact"
    assert mem.stored[0][2] >= 5  # stored with high importance


def test_no_facts_is_noop():
    mem = _FakeMemory()
    c = MemoryConsolidator(memory=mem)
    assert c.consolidate("User: hava bugun nasil | Bot: guzel") == []
    assert mem.stored == []


def test_consolidate_mirrors_fact_to_social_db(tmp_path):
    from modules.cognitive_memory.db import SocialDB

    db = SocialDB(path=tmp_path / "social.sqlite3", wal=False)
    mem = _FakeMemory()
    c = MemoryConsolidator(memory=mem, social_db=db)
    facts = c.consolidate("benim adim Emir", speaker="Emir")
    assert facts == ["user name is Emir"]
    rec = db.persons.get_by_name("Emir")
    assert rec is not None
    moments = db.moments.top_for_person(rec["id"], limit=5)
    assert any("user name is Emir" in str(m.get("text", "")) for m in moments)


class _LLM:
    """Answers with one fact, unless the PC with the model is off."""

    def __init__(self, on: bool = True):
        self.on, self.asked = on, []

    def chat(self, model, messages, options=None):
        self.asked.append(messages[0]["content"])
        if not self.on:
            raise ConnectionError("the PC is off")
        return {"message": {"content": '[7, {"name": "Ayşe", "summary": "Sister", "confidence": "high"}, '
                                       '{"kind": "people", "name": "Ayşe", "summary": "Emir has a sister called Ayşe"}]'}}


class _World:
    def __init__(self):
        self.facts = []

    def observe(self, fact):
        self.facts.append(fact["summary"])


def _until(check, seconds=4.0):
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        time.sleep(0.02)
    return check()


@pytest.fixture
def start(tmp_path):
    """A robot that is switched on: what it did not learn in its last life lies in the same file."""
    running = []

    def build(llm, world, quiet_s=0.0):
        mind = MemoryConsolidator(world_memory=world, llm_client=llm)
        mind.quiet_s, mind.retry_s = quiet_s, 0.1
        mind.resume(str(tmp_path / "memory_waiting.json"))
        running.append(mind)
        return mind

    yield build
    for mind in running:
        mind.shutdown()


def test_what_was_said_before_the_switch_off_is_learned_after_the_next_start(start):
    llm, world = _LLM(), _World()
    before = start(llm, world, quiet_s=60.0)
    before.consolidate("Kardeşimin adı Ayşe", speaker="Emir")
    before.shutdown()
    assert llm.asked == []

    start(llm, world)
    assert _until(lambda: world.facts == ["Emir has a sister called Ayşe"])
    assert "Kardeşimin adı Ayşe" in llm.asked[0]


def test_nothing_is_learned_while_somebody_talks(start):
    llm, world = _LLM(), _World()
    before = start(llm, world, quiet_s=60.0)
    before.consolidate("Kardeşimin adı Ayşe", speaker="Emir")
    before.shutdown()

    mind = start(llm, world, quiet_s=0.8)
    for _ in range(6):
        mind.somebody_talks()  # called again and again, and no answer was ever finished
        time.sleep(0.25)
    assert llm.asked == []
    assert _until(lambda: world.facts)


def test_nothing_is_lost_while_the_pc_with_the_model_is_off(start):
    llm, world = _LLM(on=False), _World()
    mind = start(llm, world)
    mind.consolidate("Kardeşimin adı Ayşe", speaker="Emir")
    assert _until(lambda: len(llm.asked) >= 2) and world.facts == []
    llm.on = True
    assert _until(lambda: world.facts)
    asked = len(llm.asked)
    time.sleep(1.2)
    assert len(llm.asked) == asked and len(world.facts) == 1


def test_a_question_puts_learning_off_and_nothing_is_lost(start, monkeypatch):
    queue = ModelQueue()
    queue.own_wait_s = 0.05
    monkeypatch.setattr("modules.common.model_queue.MODEL_QUEUE", queue)
    queue.person_asks("turn")
    llm, world = _LLM(), _World()
    mind = start(llm, world)
    mind.consolidate("Kardeşimin adı Ayşe", speaker="Emir")
    time.sleep(0.8)
    assert llm.asked == [] and world.facts == []
    queue.person_is_answered("turn")
    assert _until(lambda: world.facts == ["Emir has a sister called Ayşe"]), "it goes on without a new talk"


def test_it_waits_for_the_brain_to_bring_its_memory(start):
    llm, world = _LLM(), _World()
    mind = start(llm, None)
    mind.consolidate("Kardeşimin adı Ayşe", speaker="Emir")
    time.sleep(1.2)
    assert llm.asked == []
    mind.world_memory = world
    assert _until(lambda: world.facts)


def test_only_the_newest_words_wait(start):
    mind = start(_LLM(on=False), _World(), quiet_s=60.0)
    mind.max_waiting = 3
    for number in range(5):
        mind.consolidate(f"Cümle {number}", speaker="Emir")
    assert [item["text"] for item in mind._pending_queue] == ["Cümle 2", "Cümle 3", "Cümle 4"]


def test_an_unreadable_file_does_not_stop_the_robot(start, tmp_path):
    (tmp_path / "memory_waiting.json").write_text("{broken", encoding="utf-8")
    world = _World()
    start(_LLM(), world).consolidate("Kardeşimin adı Ayşe", speaker="Emir")
    assert _until(lambda: world.facts)


class _Lister:
    """One note for every sentence; stops in the middle of the list when there is no room for more, as the real model does.
    Asked to check its notes it answers with ``check``."""

    def __init__(self, room=99, check="[]"):
        self.room, self.check, self.asked, self.checked = room, check, [], []

    def chat(self, model, messages, options=None):
        if "NOTES:" in messages[0]["content"]:
            self.checked.append(messages[0]["content"])
            return {"message": {"content": self.check}}
        said = [line for line in messages[0]["content"].split("CONVERSATION:\n")[1].split("\n") if line.startswith("bilgi")]
        self.asked.append(len(said))
        notes = [{"kind": "people", "name": s, "summary": s, "properties": {"a": {}}, "tags": ["b"]} for s in said]
        text = json.dumps(notes)
        if len(said) > self.room:
            text = text[: text.index(json.dumps(notes[self.room])) + 30]
        return {"message": {"content": text}}


def _told(count, pauses=()):
    """Sentences a second apart, and a minute before those in ``pauses``."""
    said, at = [], 1000.0
    for i in range(count):
        at += 60 if i in pauses else 1
        said.append({"text": f"bilgi {i:02d}", "speaker": "Emir", "persona_id": "sentry", "timestamp": at})
    return said


def _learned_from(start, llm, told, **settings):
    world = _World()
    mind = start(llm, world, quiet_s=60.0)
    for name, value in settings.items():
        setattr(mind, name, value)
    with mind._lock:
        mind._set_waiting(told)
    mind.quiet_s = 0.0
    mind._ensure_worker()
    assert _until(lambda: not mind._pending_queue, 8.0)
    return world.facts


def test_a_long_talk_is_learned_in_parts(start):
    """2026-12-29: of six things or more told in a row not one was kept, an allergy among them."""
    llm = _Lister(room=4)
    assert _learned_from(start, llm, _told(9), sentences_at_once=4) == [f"bilgi {i:02d}" for i in range(9)]
    assert llm.asked == [4, 4, 1]


def test_a_list_that_breaks_off_is_asked_for_in_halves(start):
    llm = _Lister(room=2)
    assert _learned_from(start, llm, _told(5), sentences_at_once=6) == [f"bilgi {i:02d}" for i in range(5)]
    assert llm.asked == [5, 2, 3, 1, 2]


def test_what_stands_before_the_break_is_kept_when_there_is_nothing_to_halve():
    notes = [{"name": n, "summary": n, "properties": {"x": {}}, "tags": []} for n in "ab"]
    broken = json.dumps(notes)[:-1] + ', {"name": "c", "summ'
    found, whole = MemoryConsolidator._parse_facts_json(broken)
    assert not whole and [fact["name"] for fact in found if "name" in fact] == ["a", "b"]


@pytest.mark.parametrize("answer, names", [
    ("[]", []), ("There is nothing to remember.", []), ('```json\n[{"name": "a"}]\n```', ["a"]), ("[{'name': 'a'}]", ["a"]),
])
def test_a_whole_answer_is_not_asked_for_again(answer, names):
    found, whole = MemoryConsolidator._parse_facts_json(answer)
    assert whole and [fact["name"] for fact in found] == names


def test_a_long_talk_is_cut_where_they_paused(start):
    llm = _Lister()
    _learned_from(start, llm, _told(9, pauses=(4,)), sentences_at_once=6)
    assert llm.asked == [4, 5], "'my cat' and 'its name is Pamuk' stay together"


def test_two_people_are_never_one_talk(start):
    told = _told(4)
    told[1]["speaker"] = "Ayşe"
    llm = _Lister()
    _learned_from(start, llm, told)
    assert llm.asked == [3, 1]


def test_a_question_between_two_parts_puts_off_only_the_rest(start, monkeypatch):
    queue = ModelQueue()
    queue.own_wait_s = 0.05
    monkeypatch.setattr("modules.common.model_queue.MODEL_QUEUE", queue)

    class Asked(_Lister):
        def chat(self, model, messages, options=None):
            answer = super().chat(model, messages)
            if len(self.checked) == len(self.asked) == 1:
                threading.Timer(0.2, queue.person_asks, ["turn"]).start()
            return answer

    llm, world = Asked(), _World()
    mind = start(llm, world, quiet_s=60.0)
    mind.sentences_at_once = 3
    with mind._lock:
        mind._set_waiting(_told(6))
    mind.quiet_s = 0.0
    mind._ensure_worker()
    time.sleep(1.2)
    assert len(world.facts) == 3 and len(mind._pending_queue) == 3
    queue.person_is_answered("turn")
    assert _until(lambda: len(world.facts) == 6) and llm.asked == [3, 3]


def test_the_room_for_the_list_comes_from_the_settings(start):
    seen = []

    class Room(_Lister):
        def chat(self, model, messages, options=None):
            seen.append(options["num_predict"])
            return super().chat(model, messages)

    _learned_from(start, Room(), _told(1), answer_tokens=777)
    assert seen == [777, 777], "the list and its check"


@pytest.mark.parametrize("number", [2, "2"])
def test_a_note_nobody_told_is_not_kept(start, number):
    """2026-12-27: the order "sigara iç" had become "the user smokes"."""
    check = [{"note": 1, "told": True}, {"note": number, "sentence": "bilgi 01", "told": False}, "?", {"told": False}]
    llm = _Lister(check=json.dumps(check))
    assert _learned_from(start, llm, _told(3)) == ["bilgi 00", "bilgi 02"], "a note the check does not mention stays"
    asked = llm.checked[0]
    assert "bilgi 00\nbilgi 01\nbilgi 02\n\nNOTES:\n1. bilgi 00\n2. bilgi 01\n3. bilgi 02\n" in asked


@pytest.mark.parametrize("check", ["", "All of them are right.", '[{"note": 1, "to'])
def test_a_check_that_cannot_be_read_costs_no_note(start, check):
    assert len(_learned_from(start, _Lister(check=check), _told(3))) == 3


def test_nothing_is_checked_when_nothing_was_noted(start):
    class Silent(_Lister):
        def chat(self, model, messages, options=None):
            super().chat(model, messages)
            return {"message": {"content": "[]"}}

    llm = Silent()
    assert _learned_from(start, llm, _told(2)) == [] and llm.asked == [2] and not llm.checked
