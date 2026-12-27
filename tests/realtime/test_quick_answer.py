"""What the LLM is asked, and what the robot does while it waits: the parts that decide how soon it answers."""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Dict, List

import pytest

from tests.realtime.sim_gateway import tool_call


@pytest.fixture
def agent(make_brain: Any) -> Any:
    brain = make_brain()
    brain.agent.speech_arbiter.start()
    return brain.agent


def _requests(sim: Any) -> List[Dict[str, Any]]:
    """Requests of spoken turns; warm-up and memory jobs carry no tools."""
    return [h.body for h in sim.select("/api/chat") if h.body.get("tools") and h.body.get("stream")]


def _ask(agent: Any, text: str) -> Any:
    result = agent.step(text, language="en", native_tools=True)
    assert result is not None, f"dropped without a word: {text}"
    return result


def test_small_talk_is_a_light_request(agent, sim):
    _ask(agent, "Hello, how are you today my friend?")
    request = _requests(sim)[-1]
    assert request["think"] is False
    assert len(request["tools"]) <= 12
    assert len(json.dumps(request["tools"])) < 6000


def test_a_turkish_question_reaches_the_model_untranslated(agent, sim):
    """No translation service in between: it cost half a second, and robbed the robot of its Turkish when it was slow."""
    sim.llm_script = [{"content": "joy\nMerhaba Emir, ben iyiyim."}]
    assert agent.translator is None
    assert agent.step("Merhaba, bugün nasılsın?", language="tr", native_tools=True)
    messages = _requests(sim)[-1]["messages"]
    assert messages[-1]["content"].endswith("Merhaba, bugün nasılsın?")
    assert "Reply ONLY in that language" in messages[0]["content"] and "ISO code: tr" in messages[0]["content"]
    assert sim.wait_for(lambda: "Merhaba Emir" in " ".join(sim.spoken()))
    said = sim.select("/speak/say_stream")[0].body
    assert said["language"] == "tr" and "joy" not in said["text"]


@pytest.mark.parametrize("own, told", [("en", "speak ONLY English"), ("follow_user", "Reply ONLY in that language")])
def test_a_persona_with_its_own_language_keeps_it(agent, sim, own, told):
    agent._persona_response_language = own
    assert agent.step("Merhaba, bugün nasılsın?", language="tr", native_tools=True)
    assert told in _requests(sim)[-1]["messages"][0]["content"]


def test_the_start_of_the_prompt_never_changes_between_questions(agent, sim):
    """Ollama only reuses its work for the part of the prompt that is identical to the last one."""
    _ask(agent, "Hello, how are you today my friend?")
    time.sleep(1.1)  # the clock in the status text moves on
    _ask(agent, "And what did you do yesterday evening?")
    first, second = _requests(sim)[-2:]
    assert first["tools"] == second["tools"]
    assert first["messages"][0] == second["messages"][0]
    assert "WORLD STATE" not in first["messages"][0]["content"]
    assert re.search(r"It is \d\d:\d\d now, \w+day \d{4}-\d\d-\d\d, ", second["messages"][-1]["content"])
    assert second["messages"][-1]["content"].rstrip().endswith("yesterday evening?")
    assert "WORLD STATE" not in json.dumps(second["messages"][1:-1])


def test_next_question_still_knows_what_a_tool_found(agent, sim):
    agent.tool_registry.execute = lambda name, args, **_k: "Battery is at 37 percent"
    sim.llm_script = [
        {"content": "", "tool_calls": [tool_call("get_sensor_data")]},
        {"content": "I looked it up for you."},
        {"content": "As I said before."},
    ]
    _ask(agent, "How much battery is left in you?")
    _ask(agent, "And is that enough for a walk outside?")
    assert "37 percent" in json.dumps(_requests(sim)[-1]["messages"])


def test_question_after_an_interruption_is_answered_at_once(agent, sim):
    sim.llm_delay_s = 8.0
    first = threading.Thread(target=_ask, args=(agent, "Tell me a very long story about a robot."), daemon=True)
    first.start()
    assert sim.wait_for(lambda: _requests(sim), 3.0)
    sim.llm_delay_s = 0.0
    agent.cancel_active_turn(reason="superseded_by_new_speech")
    started = time.perf_counter()
    result = _ask(agent, "Forget it, what time is it now?")
    assert result and not result.get("cancelled")
    assert result["text"]
    assert time.perf_counter() - started < 1.0


@pytest.mark.parametrize(("first", "script"), [
    ("Is the lamp in the kitchen still on?", [{"content": "", "tool_calls": [tool_call("describe_scene")]}]),
    ("What do you see in this room?", []),  # here the robot looks before it asks the model
])
def test_question_after_an_interrupted_tool_is_answered_too(agent, sim, first, script):
    running = threading.Event()

    def slow_tool(_name: str, _args: dict, **_k: Any) -> str:
        running.set()
        time.sleep(3.0)
        return "late"

    agent.tool_registry.execute = slow_tool
    sim.llm_script = [*script, {"content": "It is noon."}]
    threading.Thread(target=_ask, args=(agent, first), daemon=True).start()
    assert running.wait(3.0)
    agent.cancel_active_turn(reason="superseded_by_new_speech")
    started = time.perf_counter()
    result = _ask(agent, "Forget it, what time is it now?")
    assert result and "noon" in result["text"]
    assert time.perf_counter() - started < 1.0


def test_words_said_before_an_interruption_are_not_lost(agent, sim):
    sim.llm_delay_s = 8.0
    threading.Thread(target=_ask, args=(agent, "Set an alarm for tomorrow."), daemon=True).start()
    assert sim.wait_for(lambda: _requests(sim), 3.0)
    sim.llm_delay_s = 0.0
    agent.cancel_active_turn(reason="superseded_by_new_speech")
    _ask(agent, "At seven in the morning please.")
    assert "Set an alarm" in json.dumps(_requests(sim)[-1]["messages"])


def test_a_question_cut_short_on_purpose_is_not_answered_with_the_next(agent, sim):
    sim.llm_delay_s = 8.0
    threading.Thread(target=_ask, args=(agent, "Tell me a very long story about a robot."), daemon=True).start()
    assert sim.wait_for(lambda: _requests(sim), 3.0)
    sim.llm_delay_s = 0.0
    agent.drop_answer("wake word")
    agent.drop_answer("wake word")  # the detector and the ears both say so
    _ask(agent, "What is four plus five?")
    asked = json.dumps(_requests(sim)[-1]["messages"])
    assert "four plus five" in asked and "long story" not in asked


def test_an_answer_cut_short_is_known_as_far_as_it_came(agent):
    agent._append_history("user", "Tell me a story.")
    agent._close_unwanted("Tell me a story.", [], ["Once upon a time.", "There was a robot."])
    assert [m["content"] for m in agent._get_history_snapshot()[-2:]] == [
        "Tell me a story.",
        "Once upon a time. There was a robot...",
    ]


def test_a_short_word_fills_a_long_silence(agent, sim):
    sim.llm_delay_s = 2.5
    started = time.time()
    _ask(agent, "Can you explain how a rainbow is made?")
    said = sim.select("/speak/say_stream")
    assert said and 0.7 <= said[0].at - started <= 1.6
    assert "here" not in str(said[0].body["text"])  # the answer itself came later


def test_no_filler_when_the_answer_is_quick(agent, sim):
    _ask(agent, "Can you explain how a rainbow is made?")
    time.sleep(1.4)
    assert sim.spoken() == ["I am here."]


def test_memory_work_waits_until_the_conversation_is_over(agent, sim):
    for text in ("My name is Emre and I like tea.", "I have a dog named Karabaş at home."):
        _ask(agent, text)
    time.sleep(1.5)
    jobs = [h.body for h in sim.select("/api/chat") if "memory extractor" in json.dumps(h.body)]
    assert jobs == []

    agent.memory_consolidator.quiet_s = 0.2
    jobs = sim.wait_for(
        lambda: [h.body for h in sim.select("/api/chat") if "memory extractor" in json.dumps(h.body)], 4.0
    )
    assert len(jobs) == 1
    text = json.dumps(jobs[0], ensure_ascii=False)
    assert "Emre" in text and "Karabaş" in text


def test_facts_learned_earlier_reach_the_prompt(agent, sim):
    world = agent.memory_consolidator.world_memory
    world.observe({"kind": "people", "name": "Emre", "summary": "Emre has a dog named Karabaş"}, source="test")
    _ask(agent, "What is the name of my dog, do you know?")
    assert "Karabaş" in json.dumps(_requests(sim)[-1]["messages"], ensure_ascii=False)


def test_next_sentence_is_voiced_while_the_first_one_plays():
    from modules.agent_core.services.speech_arbiter import SpeechArbiter

    log: List[Any] = []
    playing = threading.Event()

    def speak(text: str, **_k: Any) -> None:
        log.append(("say", text))
        playing.set()
        time.sleep(0.3)

    arbiter = SpeechArbiter(speak_fn=speak)
    arbiter.set_prepare_fn(lambda text, **_k: log.append(("prepare", text)))
    arbiter.start()
    try:
        arbiter.enqueue_final_chunk("Birinci cümle.", index=0)
        assert playing.wait(1.0)
        arbiter.enqueue_final_chunk("İkinci cümle.", index=1)
        time.sleep(0.6)
    finally:
        arbiter.stop()
    assert log == [("say", "Birinci cümle."), ("prepare", "İkinci cümle."), ("say", "İkinci cümle.")]
