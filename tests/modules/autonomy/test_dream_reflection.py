from unittest.mock import MagicMock

import pytest

from modules.autonomy.services.brain_parts.decision import DecisionMixin
from modules.cognitive_memory.db import SocialDB


class DummyBrain(DecisionMixin):
    def __init__(self):
        self.state = {
            "last_interaction": 0,
            "is_bored": False,
            "is_sleeping": True,
        }
        self.config = {"behaviors": {"sleep": {"enabled": True}}}
        self.memory = MagicMock()
        self.memory.get_recent_events.return_value = [
            "User said hello to SentryBOT",
            "SentryBOT detected face of Emir",
            "User asked about the weather",
        ]
        self.mood = MagicMock()
        self.mood.state = {"happiness": 70, "energy": 40, "curiosity": 65}
        self.world_memory = MagicMock()
        self.social_db = MagicMock()
        self.agent = MagicMock()


def test_dream_reflection_heuristic_fallback():
    brain = DummyBrain()
    brain.agent = None  # No LLM available
    res = brain._run_dream_reflection()
    assert res is not None
    assert res["kind"] == "episode"
    assert res["events_reviewed"] == 3
    assert res["llm_synthesized"] is False
    assert "Dream cycle reflection" in res["summary"]
    brain.world_memory.observe.assert_called_once()


def test_dream_reflection_with_llm():
    brain = DummyBrain()
    brain.agent.generate_reflection.return_value = "Kullanıcı Emir hava durumunu sordu ve robotu dostça selamladı."
    res = brain._run_dream_reflection()
    assert res is not None
    assert res["llm_synthesized"] is True
    assert "Kullanıcı Emir hava durumunu sordu" in res["summary"]
    brain.world_memory.observe.assert_called_once()
    brain.social_db.moments.add_or_boost.assert_called_once()



@pytest.mark.parametrize("known, saved", [(False, 0), (True, 1)])
def test_the_dream_is_kept_with_the_owner_once_there_is_one(tmp_path, caplog, known, saved):
    brain = DummyBrain()
    brain.agent, brain.social_db = None, SocialDB(path=tmp_path / "social.sqlite3", wal=False)
    owner = brain.social_db.persons.set_owner("Deniz") if known else {"id": "owner"}
    brain._run_dream_reflection()
    assert len(brain.social_db.moments.list_for_person(owner["id"])) == saved
    assert not [r for r in caplog.records if "not saved" in r.getMessage()]


@pytest.mark.parametrize("answer", ["YOK", "Yok.", " yok\n"])
def test_a_day_without_news_leaves_no_memory(answer):
    """It once kept "the user goes to sleep at 06:00 every day" after a single late night."""
    brain = DummyBrain()
    brain.agent.generate_reflection.return_value = answer
    assert brain._run_dream_reflection()["llm_synthesized"] is False
    brain.world_memory.observe.assert_not_called()
    brain.social_db.moments.add_or_boost.assert_not_called()
