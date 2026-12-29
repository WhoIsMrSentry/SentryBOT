"""Half an hour with the shipped configuration: what the robot decides to do when nobody asks it anything."""
from __future__ import annotations

from collections import Counter
from itertools import groupby

import pytest

from tests.realtime.half_hour import Life, person

OWNER = person("Emir", "owner", 5, emotion="joy")
GUEST = person("Ada", "friend", 2)
CUP = {"summary": "masada kirmizi bir kupa var", "importance_score": 0.7}


@pytest.fixture
def life(make_brain, monkeypatch):
    """The brain as it runs on the robot: the Pi profile lets companion goals reach the hardware."""
    from modules.autonomy.services import robot_runtime_profile

    monkeypatch.setattr(robot_runtime_profile, "status", lambda *_a: {"ok": True, "allow_real_hardware": True})
    brain = make_brain(behaviors={"sleep": {"enabled": False}}, speech_quiet_hours={"enabled": False})
    monkeypatch.setattr(brain, "_batch04_pi_runtime_status", lambda: {"ok": True})
    return Life(brain, monkeypatch)


def _busy_half_hour(life):
    life.live(3)
    life.people = [OWNER]
    life.live(10)
    life.people = []
    life.live(4)
    life.people, life.scene = [GUEST], CUP
    life.live(5)
    life.people = []
    life.live(2)
    life.people = [OWNER]
    life.live(6)


def test_nothing_is_said_or_done_twice(life):
    _busy_half_hour(life)
    said = Counter(d.what for d in life.did("say"))
    assert said["Selam Emir"] == said["Selam Ada"] == 1
    assert max(said.values()) == 1, said.most_common(3)
    in_a_row = [(what, len(list(run))) for what, run in groupby((d.kind, d.what) for d in life.diary)]
    assert all(times == 1 for _what, times in in_a_row), [r for r in in_a_row if r[1] > 1][:5]


def test_it_speaks_up_now_and_then_and_never_wakes_the_big_model_for_a_glance(life):
    _busy_half_hour(life)
    assert life.did("llm") == []  # 120 times "your owner just appeared" before there was one decision maker
    spoken = [d.at for d in life.did("say")]
    assert 3 <= len(spoken) <= 10, life.did("say")
    assert min(b - a for a, b in zip(spoken, spoken[1:])) >= 20.0


def test_an_empty_room_is_not_talked_to(life):
    life.live(30)
    assert life.did("say", "llm") == []
    moves = [0.0, *(d.at for d in life.did("move")), life.seconds]
    assert len(moves) >= 8, "it looks dead"
    assert max(b - a for a, b in zip(moves, moves[1:])) <= 6 * 60, moves  # the goals of a quarter used up in 20 s


def test_a_silent_companion_gets_some_small_talk(life):
    life.live(5)
    life.people = [person("Emir", "owner", 5)]
    life.live(20)
    lines = [d for d in life.did("say") if d.what != "Selam Emir"]
    assert 1 <= len(lines) <= 5, life.did("say")
    assert life.brain.agent.own_words == [d.what for d in life.did("say")]  # so that an answer to it makes sense


def test_a_model_that_always_has_the_same_idea_is_heard_once(life):
    life._thought = lambda _prompt: "Bugün ne yapmak istersin?"
    life.people = [person("Ada", "friend", 2)]
    life.live(40)
    assert [d.what for d in life.did("say")].count("Bugün ne yapmak istersin?") <= 2  # the greeting and once more


def test_the_model_knows_how_long_its_owner_was_away_and_what_it_said(life):
    prompts = []
    think = life._thought
    life._thought = lambda prompt: prompts.append(prompt) or think(prompt)
    life.people = [person("Emir", "owner", 5)]
    life.live(5)
    life.people = []
    life.live(120, each_second=lambda: life._pass_time(9))
    life.people = [person("Emir", "owner", 5)]
    life.live(2)
    back = [p for p in prompts if "ritual_" in p]
    assert len(back) == 2 and "away" not in back[0] and "away for about 2 hours" in back[1]
    assert any("You already said: Selam Emir" in p for p in prompts)


def test_something_new_is_remarked_on_once(life):
    life.people = [person("Emir", "owner", 5)]
    life.live(4)
    life.scene = CUP
    prompts = []
    think = life._thought
    life._thought = lambda prompt: prompts.append(prompt) or think(prompt)
    life.live(10)
    assert sum("kupa" in p for p in prompts) == 1


def test_the_same_danger_is_called_out_once(life):
    life.scene = {**CUP, "hazards": ["bicak"]}
    life.live(4)
    warnings = [d for d in life.did("say") if "bicak" in d.what]
    assert len(warnings) == 1 and warnings[0].at <= 6.0
    life.scene = {**CUP, "hazards": ["knife 0.4m"]}
    life.live(1)
    assert sum("bıçak" in d.what for d in life.did("say")) == 1  # the camera names things in English


def test_asked_to_be_quiet_it_is_quiet_until_told_otherwise(life):
    life.people = [person("Emir", "owner", 5)]
    life.live(1)
    life.tell("Biraz sessiz ol lütfen")
    assert life.did("answer") == []  # the wish is granted, not discussed
    asked_at, anger = life.seconds, life.brain.mood["anger"]
    life.live(20)
    assert life.did("say", "llm", since=asked_at) == [] and anger < 5
    life.tell("Hava nasıl?")
    assert life.did("answer"), "a direct question is always answered"
    life.tell("Tamam, konuşabilirsin")
    life.live(15)
    assert life.did("say", since=asked_at)


def test_feelings_stay_alive_instead_of_running_into_the_wall(life):
    mood, seen = life.brain.mood, []
    life.live(12, each_second=lambda: seen.append(mood.snapshot()))
    lonely = mood.get_needs()["social"]
    assert lonely > seen[0]["social"], "being alone makes nobody less lonely"
    life.people = [OWNER]
    life.live(10, each_second=lambda: seen.append(mood.snapshot()))
    life.tell("Selam, bugün sana ne yaptığımı anlatayım")
    assert mood.get_needs()["social"] < lonely
    for axis in ("happiness", "energy", "curiosity"):
        values = [s[axis] for s in seen]
        assert 5 < min(values) and max(values) < 98, (axis, min(values), max(values))


def test_it_talks_less_to_somebody_who_never_answers(life):
    decisions = life.brain.decisions
    life.people = [person("Emir", "owner", 5)]
    life.live(45)
    ignored = decisions.learned("chat")
    assert ignored < 0
    life.live(60, each_second=lambda: life.diary[-1:] and life.diary[-1].kind == "say"
              and 3 < life.seconds - life.diary[-1].at < 5 and life.tell("Evet, çok güzel"))
    assert decisions.learned("chat") > ignored
