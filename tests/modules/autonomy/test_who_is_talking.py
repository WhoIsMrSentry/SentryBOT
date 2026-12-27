"""Whose words these are, and whom the robot follows when somebody says "follow me"."""
from __future__ import annotations

import time

import pytest

from modules.autonomy.services.brain import AutonomyBrain


class _Client:
    def __init__(self, known=("Emir",)):
        self.known, self.asked = known, []

    def start_face_follow(self, person=None):
        self.asked.append(person)
        return {"ok": True} if person is None or person in self.known else {"ok": False, "error": "face_unknown"}

    def stop_face_follow(self):
        self.asked.append("stop")
        return {"ok": True}


@pytest.fixture
def brain():
    brain = AutonomyBrain.__new__(AutonomyBrain)
    brain.config, brain.state, brain.said = {}, {}, []
    brain.owner_cfg = {"name": "Emir", "speaker_window_s": 10}
    brain.client = _Client()
    brain.memory = type("M", (), {"add_event": lambda self, text: None})()
    brain._resolve_autonomy_language = lambda language: language
    brain._speak_with_mood = lambda text, **_k: brain.said.append(text)
    brain._current_people, brain._people_distance = {}, {}
    return brain


def test_the_words_belong_to_who_is_there_now(brain):
    now = time.time()
    brain._current_people = {"Ayşe": now - 8, "Emir": now - 1}  # Ayşe has left
    assert brain._guess_active_person() == "Emir"
    brain._current_people = {"Emir": now - 1, "Ayşe": now - 1.1}
    brain._people_distance = {"Emir": 0.8, "Ayşe": 2.5}
    assert brain._guess_active_person() == "Emir"  # both are there, the nearer one talks
    brain._people_distance = {"Emir": None, "Ayşe": 1.0}
    assert brain._guess_active_person() == "Ayşe"
    brain._current_people = {"Emir": now - 60}
    assert brain._guess_active_person() is None
    brain._current_people = {}
    assert brain._guess_active_person() is None


@pytest.mark.parametrize("sentence, speaker, asked, said", [
    ("beni takip et", "Emir", ["Emir"], "Tamam Emir, gözüm sende."),
    ("beni takip etmeye başla", "Emir", ["Emir"], "Tamam Emir, gözüm sende."),
    ("beni takip et", "Ayşe", ["Ayşe", None], "en yakınımdaki"),  # known by voice only
    ("beni izle", "Unknown", [None], "en yakınımdaki"),
    ("beni takip et", None, [None], "en yakınımdaki"),
    ("beni takip etme", "Emir", ["stop"], "durdurdum"),
    ("beni izlemeyi bırak", "Emir", ["stop"], "durdurdum"),
    ("beni takip etmeni istemiyorum", "Emir", ["stop"], "durdurdum"),
])
def test_follow_me_means_the_one_who_says_it(brain, sentence, speaker, asked, said):
    brain.state["last_speaker"] = "Mehmet"  # talked an hour ago
    assert brain._handle_follow_commands(sentence, speaker, "tr")
    assert brain.client.asked == asked and said in brain.said[0]


def test_other_sentences_are_not_about_following(brain):
    assert not brain._handle_follow_commands("bugün maçı takip ettin mi", "Emir", "tr")
    assert not brain._handle_follow_commands("bu diziyi izle", "Emir", "tr")
    brain.client.start_face_follow = lambda person=None: None  # the camera part does not answer
    assert brain._handle_follow_commands("follow me", None, "en") and "can't" in brain.said[0]
