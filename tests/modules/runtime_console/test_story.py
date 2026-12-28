"""The log in short sentences: what one evening with the robot really wrote, and what people get to read of it."""
from __future__ import annotations

import io
import logging
import time

import pytest

from modules.agent_core.services.tools.tool_schemas import get_all_tool_definitions
from modules.runtime_console.dashboard import RuntimeConsoleLogHandler, TerminalStory
from modules.runtime_console.story import Story, StoryHandler, module_of, modules, sentences

T0 = 1_800_000_000.0
STAGES = "{'speech.answering': 674.0, 'agent.request': 721.9, 'tts.chunk_start': 2630.4}"


def _story():
    story, out = Story(), io.StringIO()
    story.listen(TerminalStory(out, colors=False, max_width=120))
    return story, out


def _say(story: Story, name: str, text: str, at: float = 0.0, level: int = logging.INFO, turn: str = "") -> None:
    story.feed(name, level, text, T0 + at, turn)


def _conversation(story: Story) -> None:
    _say(story, "speech.api", "STT >>> GitHub hesabını incele (lang=tr voice=-)")
    _say(story, "autonomy.vocal", "Heard: GitHub hesabını incele", turn="a1")
    _say(story, "agent.speech_arbiter", "SpeechArbiter dispatching speech: 'Bir düşüneyim...' (lang=tr)", 0.5)
    _say(story, "agent.tools", "LLM called tool: web_search({'query': 'robot github'})", 1)
    _say(story, "agent.tools", "Tool web_search took 1804 ms", 2.8)
    _say(story, "agent.tools", "LLM called tool: express_emotion({'emotion': 'joy'})", 3)
    _say(story, "agent.speech_arbiter", "SpeechArbiter dispatching speech: 'Üç proje buldum.' (lang=tr)", 3)
    _say(story, "autonomy.vocal", "🤖 SentryBOT Reply [tr]: Üç proje buldum.", 3.1)
    _say(story, "autonomy.vocal", f"Spoken turn a1, ms after the sentence: {STAGES}", 3.2)


def test_one_conversation_is_one_block_and_the_sentence_stands_there_once() -> None:
    story, out = _story()
    _conversation(story)
    _, events = story.since()
    assert len(events) == 1
    turn = events[0]
    assert (turn["you"], turn["answer"]) == ("GitHub hesabını incele", "Üç proje buldum.")
    assert (turn["first_s"], turn["heard_s"], turn["open"]) == (2.6, 0.7, False)
    assert [(s["module"], s["text"], s["s"]) for s in turn["steps"]] == [("beyin", "İnternette aradı: robot github", 1.8)]
    printed = [line for line in out.getvalue().splitlines() if line.strip()]
    assert len(printed) == 3  # question, what was done, answer
    assert "Siz" in printed[0] and printed[1].endswith("1,8 sn") and "Robot" in printed[2] and printed[2].endswith("2,6 sn")


def test_the_same_trouble_is_counted_and_not_written_again() -> None:
    story, out = _story()
    for n in range(12):
        _say(story, "autonomy.client", f"direct call arduino/request failed ({n} so far): ESP bridge paused (unreachable); retry in {n}s",
             n, logging.WARNING)
    _, events = story.since()
    assert [(e["module"], e["level"], e["count"]) for e in events] == [("hareket", "warn", 12)]
    assert "retry in 11s" in events[0]["detail"]
    lines = out.getvalue().splitlines()
    assert len(lines) == 2 and lines[1].endswith("10 kez")


def test_nothing_comes_between_a_question_and_its_answer_but_an_error() -> None:
    story, out = _story()
    _say(story, "autonomy.vocal", "Heard: merhaba", turn="b")
    _say(story, "autonomy", "Emotion shifted to joy", 1)
    _say(story, "speak.player", "it broke", 1, logging.ERROR)
    _say(story, "autonomy.vocal", "🤖 SentryBOT Reply [tr]: Merhaba!", 2)
    _say(story, "autonomy.vocal", "Spoken turn b, ms after the sentence: {}", 2)
    names = [line.split()[1] if line[1:2].isdigit() else line.split()[1] for line in out.getvalue().splitlines() if line.strip()]
    assert names == ["Siz", "Ses", "Robot", "Yüz"]
    assert "Duygu değişti: sevinçli" in out.getvalue()


def test_a_shortcut_answers_with_what_was_spoken() -> None:
    story, _ = _story()
    _say(story, "autonomy.vocal", "Heard: shut down the system", turn="c")
    _say(story, "agent.speech_arbiter", "SpeechArbiter dispatching speech: 'Shall I turn off?' (lang=en)", 1)
    _say(story, "autonomy.vocal", "Spoken turn c, ms after the sentence: {}", 2)
    _say(story, "agent.speech_arbiter", "SpeechArbiter dispatching speech: 'I am bored.' (lang=en)", 60)
    first, second = story.since()[1]
    assert first["answer"] == "Shall I turn off?"
    assert (second["module"], second["text"]) == ("ses", "Kendiliğinden: I am bored.")


def test_an_answer_spoken_after_its_turn_is_told_once_with_the_question() -> None:
    story, out = _story()
    _say(story, "autonomy.vocal", "Heard: saat kaç", turn="d")
    _say(story, "autonomy.vocal", "Spoken turn d, ms after the sentence: {'speech.answering': 0.1}", 1.5)
    assert story.current() is not None and "cevap vermedi" not in out.getvalue()
    _say(story, "agent.speech_arbiter", "SpeechArbiter dispatching speech: 'Saat on dört.' (lang=tr)", 1.6)
    assert story.current() is None
    assert out.getvalue().count("Robot") == 1 and "Saat on dört." in out.getvalue()


def test_a_question_without_an_answer_ends_by_itself(monkeypatch) -> None:
    monkeypatch.setattr("modules.runtime_console.story._LATE_ANSWER_S", 0.05)
    story, out = _story()
    _say(story, "autonomy.vocal", "Heard: saat kaç", turn="e")
    _say(story, "autonomy.vocal", "Spoken turn e, ms after the sentence: {}", 1)
    deadline = time.monotonic() + 5
    while story.current() is not None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert story.current() is None and out.getvalue().count("(cevap vermedi)") == 1


def test_it_is_known_when_the_language_model_is_gone() -> None:
    story, out = _story()
    _say(story, "autonomy.vocal", "Heard: merhaba", turn="f")
    _say(story, "autonomy.vocal", "No answer from the model, giving an offline reply.", 1, logging.WARNING)
    assert story.model_is_gone and "Dil modeline ulaşılamıyor" in out.getvalue()
    _say(story, "autonomy.vocal", "Heard: merhaba", 9, turn="g")
    _say(story, "autonomy.vocal", "🤖 SentryBOT Reply [tr]: Merhaba!", 11)
    assert not story.model_is_gone


def test_who_asks_again_gets_only_what_is_new() -> None:
    story, _ = _story()
    _say(story, "autonomy", "Emotion shifted to joy")
    rev, events = story.since()
    assert len(events) == 1 and story.since(rev) == (rev, [])
    _say(story, "autonomy", "Emotion shifted to joy", 1)
    later, events = story.since(rev)
    assert later > rev and events[0]["count"] == 2


def test_technical_lines_stay_in_the_file_and_unknown_trouble_is_shown() -> None:
    story, out = _story()
    _say(story, "speak.player", "Played audio: 0.96s @ 48000 Hz via default")
    _say(story, "arduino_serial.service", "emergency stop state not read", level=logging.DEBUG)
    assert story.since()[1] == []
    _say(story, "camera.capture", "something new went wrong (3 so far)", level=logging.WARNING)
    _say(story, "py.warnings", "/a/lib/fastapi/utils.py:303: UserWarning: Duplicate name\n  warnings.warn()", level=logging.WARNING)
    assert [e["text"] for e in story.since()[1]] == ["something new went wrong", "Kütüphane uyarısı: Duplicate name"]
    assert "Görme" in out.getvalue() and "⚠" in out.getvalue()


@pytest.mark.parametrize(
    ("logger_name", "module"),
    [("speech.ears", "duyma"), ("modules.vlm_bridge.api", "gorme"), ("agent.tools", "beyin"), ("speak.api", "ses"),
     ("cognitive_memory.embedding_hook", "hafiza"), ("neopixel.driver", "yuz"), ("arduino_serial.service", "hareket"),
     ("autonomy.vocal", "otonomi"), ("somebody.else", "sistem")],
)
def test_every_logger_has_a_module(logger_name: str, module: str) -> None:
    assert module_of(logger_name) == module


def test_the_sentences_fit_the_program() -> None:
    known = {item["function"]["name"] for item in get_all_tool_definitions()}
    told = sentences()["tools"]
    assert known <= set(told), known - set(told)
    assert {step[0] for step in told.values() if step} <= set(modules())
    assert {rule["module"] for _, rule in sentences()["rules"] if "module" in rule} <= set(modules())
    assert len({look["color"] for look in modules().values()}) == 9


def test_handlers_feed_the_story_and_making_one_prints_nothing(capsys) -> None:
    story = Story()
    log = logging.Logger("speak.test")
    log.addHandler(StoryHandler(story=story))
    try:
        raise ValueError("no speaker")
    except ValueError:
        log.exception("cannot play")
    event = story.since()[1][0]
    assert event["level"] == "error" and "ValueError: no speaker" in event["detail"]

    printing = RuntimeConsoleLogHandler(story=Story(), colors=False)
    assert capsys.readouterr().out == ""
    printing.emit(logging.LogRecord("autonomy", logging.INFO, __file__, 1, "Emotion shifted to %s", ("joy",), None))
    assert "Duygu değişti: sevinçli" in capsys.readouterr().out
    printing.close()


def test_a_terminal_without_these_letters_does_not_stop_the_robot() -> None:
    out = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    TerminalStory(out, colors=True)("line", _one_event())
    out.seek(0)
    assert "Duygu de" in out.read()


def _one_event():
    seen, story = [], Story()
    story.listen(lambda _what, event: seen.append(event))
    _say(story, "autonomy", "Emotion shifted to joy")
    return seen[0]
