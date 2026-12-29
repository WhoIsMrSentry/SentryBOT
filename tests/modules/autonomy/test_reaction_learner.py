"""Learning from people's reactions, and understanding when they want silence."""
from __future__ import annotations

import pytest

from modules.autonomy.config_loader import load_config
from modules.autonomy.services.reaction_learner import QuietWords, ReactionLearner

DAY = 86400.0


@pytest.fixture
def cfg(tmp_path):
    return {**load_config()["decision_center"]["learning"], "path": str(tmp_path / "reactions.json")}


@pytest.fixture
def learner(cfg):
    return ReactionLearner(cfg)


@pytest.mark.parametrize("react,better", [
    (lambda learner: learner.answered(105.0), True),
    (lambda learner: learner.smiled(105.0), True),
    (lambda learner: learner.watch(200.0), False),
    (lambda learner: learner.silenced(105.0), False),
])
def test_reactions_teach(learner, react, better):
    learner.said("chat", 100.0)
    react(learner)
    assert (learner.weight("chat") > 0) is better and learner.weight("chat") != 0
    assert learner.weight("remark") == 0


def test_an_empty_room_and_an_old_smile_teach_nothing(learner):
    learner.said("chat", 100.0)
    learner.watch(200.0, still_here=False)
    learner.said("chat", 300.0, smiling=True)
    learner.smiled(301.0)
    learner.watch(302.0)
    assert learner.weight("chat") == 0


def test_a_late_answer_belongs_to_something_else(learner, cfg):
    learner.said("chat", 100.0)
    learner.answered(101.0 + cfg["answer_window_s"])
    assert learner.weight("chat") == 0


def test_the_effect_is_bounded_and_fades(learner, cfg):
    for i in range(50):
        learner.said("chat", 1000.0 * i)
        learner.silenced(1000.0 * i + 1)
    worst = learner.weight("chat")
    assert worst == pytest.approx(-cfg["limit"])
    learner.watch(50000.0 + cfg["half_life_days"] * DAY)
    assert learner.weight("chat") == pytest.approx(worst / 2, rel=0.02)


def test_it_is_remembered_after_a_restart(learner, cfg):
    learner.said("chat", 100.0)
    learner.answered(101.0)
    assert learner.changed
    learner.save()
    again = ReactionLearner(cfg)
    again.watch(102.0)
    assert again.weight("chat") == pytest.approx(learner.weight("chat"), abs=1e-3) and not learner.changed


def test_a_broken_file_is_no_reason_to_stop(cfg):
    with open(cfg["path"], "w", encoding="utf-8") as file:
        file.write("{broken")
    assert ReactionLearner(cfg).weight("chat") == 0


@pytest.mark.parametrize("text,meaning", [
    ("Sus!", "quiet"), ("Sentry, biraz sessiz ol lütfen.", "quiet"), ("SESSİZ OL", "quiet"), ("sessiz ol artık", "quiet"),
    ("Beni rahatsız etme", "quiet"), ("rahatsiz etme", "quiet"), ("Please stop talking", "quiet"), ("Don't talk.", "quiet"),
    ("Tamam, konuşabilirsin", "talk"), ("You can talk now", "talk"),
    ("Sessiz bir yer biliyor musun?", ""), ("Annem bana sus dedi", ""), ("Hava nasıl?", ""), ("Tamam", ""), ("", ""),
    ("Susadım", ""), ("Sessiz mod nedir", ""), ("Konuşma tanıma nasıl çalışıyor?", ""),
])
def test_only_a_plain_request_for_silence_counts(text, meaning):
    words = QuietWords(load_config()["decision_center"]["quiet"])
    assert words.meaning(text) == meaning
