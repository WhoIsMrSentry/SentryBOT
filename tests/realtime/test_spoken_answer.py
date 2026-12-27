"""What the robot says aloud when the LLM needs a tool before it can answer."""
from __future__ import annotations

import pytest

from tests.realtime.sim_gateway import tool_call


@pytest.fixture
def agent(make_brain, sim):
    brain = make_brain()
    brain.agent.tool_registry.execute = lambda name, args, **_k: "Obstacle at 42 cm"
    brain.agent.speech_arbiter.start()
    return brain.agent


def _ask(agent, sim, *script):
    sim.llm_script = list(script)
    before = len(sim.spoken())
    result = agent.step("Can you tell me what is right in front of you now?", language="en", native_tools=True)
    sim.wait_for(lambda: len(sim.spoken()) - before >= 2, 2.0)
    return result, " ".join(sim.spoken()[before:])


def test_answer_after_a_tool_is_spoken_and_remembered(agent, sim):
    result, said = _ask(
        agent, sim,
        {"content": "Let me check my sensors.", "tool_calls": [tool_call("get_sensor_data")]},
        {"content": "There is a wall forty two centimetres away."},
    )
    assert "wall forty two" in said
    assert said.index("sensors") < said.index("wall")
    assert "wall forty two" in result["text"]


def test_repeated_preamble_is_not_spoken_twice(agent, sim):
    _result, said = _ask(
        agent, sim,
        {"content": "Let me check my sensors.", "tool_calls": [tool_call("get_sensor_data")]},
        {"content": "Let me check my sensors. The way is clear for two metres."},
    )
    assert said.count("check my sensors") == 1
    assert "clear for two metres" in said


@pytest.mark.parametrize("answer", [
    ["Kırmızı topu sola, mavi topu sağa koy.", "Sonra mavi topu sola, kırmızı topu sağa koy.", "Bitti."],
    ["Çayı demle ve beş dakika bekle.", "Sütü ısıt.", "Çayı süz ve sütü ekle.", "Beş dakika daha bekle."],
])
def test_no_sentence_of_one_answer_is_left_out(agent, sim, answer):
    _result, said = _ask(agent, sim, {"content": " ".join(answer)})
    sim.wait_for(lambda: answer[-1] in sim.spoken()[-1], 2.0)
    assert " ".join(sim.spoken()) == " ".join(answer)


def test_what_the_tool_changed_is_said_although_it_sounds_alike(agent, sim):
    _result, said = _ask(
        agent, sim,
        {"content": "The front door is closed now.", "tool_calls": [tool_call("get_sensor_data")]},
        {"content": "The front door is open now."},
    )
    assert "open" in said


def test_one_small_word_is_an_answer(agent, sim):
    sim.llm_script = [{"content": "joy\nevet"}]
    result = agent.step("Beni duyuyor musun, orada mısın?", language="tr", native_tools=True)
    assert sim.wait_for(lambda: sim.spoken() == ["evet"], 2.0), sim.spoken()
    assert result["text"] == "evet"


def test_asking_for_tools_again_and_again_ends(agent, sim):
    wish = {"content": "", "tool_calls": [tool_call("find_tool", need="qwertz")]}
    agent.max_steps = agent.fast_path_max_steps = 3
    sim.llm_script = [wish] * 40
    agent.step("Can you tell me what is right in front of you now?", language="en", native_tools=True)
    asked = [h.body for h in sim.select("/api/chat") if h.body.get("tools")]
    assert len(asked) <= 5  # one more than allowed for the only search that found something, one to recover
    assert "find_tool" not in {tool["function"]["name"] for tool in asked[-1]["tools"]}


def test_nothing_is_added_when_the_tool_itself_spoke(agent, sim):
    _result, said = _ask(
        agent, sim,
        {"content": "", "tool_calls": [tool_call("speak", text="Hello there")]},
        {"content": "I said hello to everybody in this room."},
    )
    assert "everybody" not in said
