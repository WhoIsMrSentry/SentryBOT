"""The rules of the one decision maker, each on its own, with the shipped configuration."""
from __future__ import annotations

import pytest

from modules.autonomy.config_loader import load_config
from modules.autonomy.services.decision_center import DecisionCenter, Situation, Wish

COMPANY = Situation(somebody_here=True)


@pytest.fixture
def cfg():
    return load_config()["decision_center"]


@pytest.fixture
def center(cfg):
    return DecisionCenter(cfg)


def _wish(kind, topic="", need=1.0, **more):
    return Wish(kind, lambda: None, topic=topic, need=need, **more)


def _do(center, wish, situation, now):
    """Decide and finish at once; the key of what was done."""
    chosen = center.decide([wish] if isinstance(wish, Wish) else wish, situation, now)
    if chosen is not None:
        center.finished(chosen, said=center.speaks(chosen.kind))
    return chosen.key if chosen else ""


def _why_not(center):
    return center.status()["scores"][0]["why_not"]


def test_the_strongest_wish_wins_and_doing_nothing_is_an_answer(center):
    assert _do(center, [_wish("pastime", "blink", 0.5), _wish("goal", "look", 1.0)], Situation(), 100.0) == "goal:look"
    assert _do(center, _wish("pastime", "stretch", 0.1), Situation(), 200.0) == ""
    assert _why_not(center) == "not worth it"


@pytest.mark.parametrize("situation,reason", [
    (Situation(), "nobody here"),
    (Situation(somebody_here=True, talking=True), "conversation"),
    (Situation(somebody_here=True, last_talk_at=95.0), "conversation just ended"),
    (Situation(somebody_here=True, quiet=True), "quiet"),
])
def test_small_talk_waits_for_the_right_moment(center, situation, reason):
    assert _do(center, _wish("chat"), situation, 100.0) == ""
    assert _why_not(center) == reason
    assert _do(center, _wish("chat"), COMPANY, 100.0) == "chat:"


def test_a_warning_waits_for_nothing_but_is_not_repeated(center):
    worst = Situation(talking=True, quiet=True, last_talk_at=100.0)
    running = center.decide([_wish("goal", "look")], Situation(), 99.0)
    assert running is not None
    assert _do(center, _wish("hazard", "knife"), worst, 100.0) == "hazard:knife"
    assert _do(center, _wish("hazard", "knife"), worst, 130.0) == ""
    assert _do(center, _wish("hazard", "fire"), worst, 131.0) == "hazard:fire"


def test_a_returning_friend_is_welcomed_even_when_it_has_to_be_silent(center):
    assert _do(center, _wish("chat"), COMPANY, 100.0)
    assert _do(center, _wish("remark", "a cup", novelty=1.0), COMPANY, 110.0) == ""
    assert _why_not(center) == "spoke a moment ago"
    quiet = Situation(somebody_here=True, quiet=True)
    assert _do(center, _wish("greet", "Ada"), quiet, 111.0) == "greet:Ada"


def test_whoever_comes_in_is_not_kept_waiting(center):
    assert center.decide([_wish("goal", "look")], Situation(), 100.0) is not None  # still on it
    just_talked = Situation(somebody_here=True, last_talk_at=100.0)
    assert _do(center, _wish("greet", "Ada"), just_talked, 101.0) == "greet:Ada"
    assert _do(center, _wish("greet", "Emir"), Situation(somebody_here=True, talking=True), 102.0) == ""


def test_the_same_kind_of_deed_wears_off_and_comes_back(center, cfg):
    wishes = [_wish("chat", need=0.7), _wish("attend", "Emir")]
    done = [(_do(center, wishes, COMPANY, float(t)), t) for t in range(0, 3600, 5)]
    chats = [t for key, t in done if key == "chat:"]
    assert len(chats) >= 3 and min(b - a for a, b in zip(chats, chats[1:])) >= cfg["kinds"]["chat"]["repeat_after_s"]


def test_never_the_same_thing_twice_in_a_row(center):
    assert _do(center, _wish("chat"), COMPANY, 100.0)
    assert _do(center, _wish("chat"), COMPANY, 9000.0) == ""
    assert _why_not(center) == "twice in a row"
    assert _do(center, _wish("attend", "Emir"), COMPANY, 9001.0) and _do(center, _wish("chat"), COMPANY, 9010.0)


def test_it_never_talks_more_than_its_budget(cfg):
    kinds = {"chat": {"base": 9.0, "speaks": True}, "remark": {"base": 9.0, "speaks": True}}
    center = DecisionCenter({**cfg, "kinds": kinds, "max_spoken_per_hour": 4})
    said = [t for t in range(0, 3500, 5) if _do(center, [_wish("chat"), _wish("remark")], COMPANY, float(t))]
    assert len(said) == 4


def test_a_raised_wish_waits_a_while_and_then_no_longer_makes_sense(center, cfg):
    busy, wait_s = Situation(somebody_here=True, talking=True), cfg["kinds"]["greet"]["wait_s"]
    center.offer(_wish("greet", "Ada"), 100.0)
    assert center.decide([], busy, 100.0) is None
    assert center.decide([], COMPANY, 100.0 + wait_s - 1).topic == "Ada"
    center.offer(_wish("greet", "Emir"), 200.0)
    assert center.decide([], COMPANY, 200.0 + wait_s + 1) is None


def test_one_deed_at_a_time_and_a_lost_one_blocks_nobody_for_long(center, cfg):
    assert center.decide([_wish("goal", "look")], Situation(), 100.0) is not None  # never reports back
    assert center.decide([_wish("pastime", "blink")], Situation(), 110.0) is None
    assert _why_not(center) == "busy"
    assert center.decide([_wish("pastime", "blink")], Situation(), 101.0 + cfg["deed_time_limit_s"]) is not None


def test_a_line_that_was_not_said_after_all_does_not_count_as_talking(center):
    chosen = center.decide([_wish("chat")], COMPANY, 100.0)
    center.finished(chosen, said=False)
    assert _do(center, _wish("remark", "a cup", novelty=1.0), COMPANY, 106.0) == "remark:a cup"


def test_it_gets_used_to_a_noise_that_goes_on(center):
    heard = [center.grant(_wish("sound", side), float(t)) for t, side in enumerate(["left", "right"] * 10)]
    assert 1 <= sum(heard) <= 3
    assert center.grant(_wish("sound", "left"), 600.0)


def test_what_people_taught_it_changes_what_it_does(cfg):
    taught = {"chat": 0.0}
    center = DecisionCenter(cfg, learned=lambda kind: taught.get(kind, 0.0))
    wish = _wish("chat", need=0.6)
    assert _do(center, wish, COMPANY, 100.0) and _do(center, _wish("attend", "Emir"), COMPANY, 200.0)
    taught["chat"] = -0.2
    assert _do(center, wish, COMPANY, 100.0 + 3600.0) == ""


def test_every_goal_that_is_left_to_another_wish_really_has_one(cfg):
    assert set(cfg["covered_goals"]) == {"social_check_in", "seek_owner_or_invite", "calm_idle"}
    assert {"chat", "scan", "pastime"} <= set(cfg["kinds"])


def test_without_settings_it_does_nothing_at_all():
    assert DecisionCenter({}).decide([_wish("chat")], COMPANY, 1.0) is None
