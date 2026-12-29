"""Tests for config-driven need axes on MoodManager."""
from __future__ import annotations

from modules.autonomy.services.mood import MoodManager


def _cfg():
    return {
        "defaults": {
            "mood": {
                "needs": {
                    "social": {"initial": 60, "decay_per_s": 0.1, "interaction_fill": 20},
                    "stimulation": {"initial": 30, "growth_per_s": 0.2, "interaction_drain": 15},
                    "rest": {"initial": 70, "drain_per_s": 0.05},
                }
            }
        }
    }


def test_needs_initialized_from_config():
    mood = MoodManager(_cfg(), social_db=None)
    needs = mood.get_needs()
    assert needs["social"] == 60.0
    assert needs["stimulation"] == 30.0
    assert needs["rest"] == 70.0


def test_satisfy_need_lowers_social_and_stimulation():
    mood = MoodManager(_cfg(), social_db=None)
    mood.satisfy_need("social", 25)
    mood.satisfy_need("stimulation", 10)
    needs = mood.get_needs()
    assert needs["social"] == 35.0
    assert needs["stimulation"] == 20.0


def test_update_grows_stimulation_and_drains_rest():
    mood = MoodManager(_cfg(), social_db=None)
    mood.last_update -= 5.0
    mood.update()
    needs = mood.get_needs()
    assert needs["stimulation"] > 30.0
    assert needs["rest"] < 70.0


def test_loneliness_grows_alone_and_a_talk_takes_it_away():
    mood = MoodManager({"defaults": {"mood": {"needs": {"social": {"initial": 50, "growth_per_s": 0.1,
                        "growth_in_company_per_s": 0.0, "talk_relief": 25}}}}}, social_db=None)
    mood.last_update -= 100.0
    mood.update()
    assert 59.0 < mood.get_needs()["social"] < 61.0
    mood.last_update -= 100.0
    mood.update(company=True)
    assert 59.0 < mood.get_needs()["social"] < 61.0
    mood.talked_with_somebody()
    assert mood.get_needs()["social"] < 40.0


def test_feelings_come_to_rest_from_both_sides():
    config = {"defaults": {"mood": {"baseline": {"happiness": 55}, "half_life_s": {"happiness": 100}}}}
    for start, halfway in ((95, 75), (15, 35)):
        mood = MoodManager(config, social_db=None)
        mood.state["happiness"] = start
        mood.last_update -= 100.0
        mood.update()
        assert abs(mood["happiness"] - halfway) < 0.5


def test_praise_makes_less_lonely():
    mood = MoodManager(_cfg(), social_db=None)
    mood.apply_affective_event("user_praise")
    assert mood.get_needs()["social"] == 40.0
