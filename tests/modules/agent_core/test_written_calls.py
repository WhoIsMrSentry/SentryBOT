"""Tool calls the real model (Gemma through Ollama) wrote into its answer as text; the samples were recorded from it."""
from __future__ import annotations

import pytest

from modules.agent_core.services.written_calls import WrittenCalls, feeling_rule, only_feelings, read_answer


TOOLS = [{"function": {"name": n}} for n in ("get_sensor_data", "express_emotion", "set_lights", "oled_face")]
LIGHT = 'set_lights{color:[255,0,0],effect:<|"|>SOLID<|"|>}'


def _streamed(text: str, size: int):
    reader = WrittenCalls(TOOLS)
    said = "".join(reader.feed(text[i : i + size]) for i in range(0, len(text), size)) + reader.finish()
    return said.strip(), [(c["function"]["name"], c["function"]["arguments"]) for c in reader.calls]


@pytest.mark.parametrize("size", [1, 3, 7, 1000])
@pytest.mark.parametrize(
    "text, said, calls",
    [
        (LIGHT + '\noled_face{expression:<|"|>Winking<|"|>}', "",
         [("set_lights", {"color": [255, 0, 0], "effect": "SOLID"}), ("oled_face", {"expression": "Winking"})]),
        ("get_sensor_data{}", "", [("get_sensor_data", {})]),
        ("get_sensor_data()", "", [("get_sensor_data", {})]),
        ('set_lights(effect="SOLID", color=\'blue\')', "", [("set_lights", {"effect": "SOLID", "color": "blue"})]),
        ('Peki. set_lights(color=[0, 0, 255], on=true,\n text="a) b\\nc") Oldu.', "Peki.  Oldu.",
         [("set_lights", {"color": [0, 0, 255], "on": True, "text": "a) b\nc"})]),
        ("Tamam! <|tool_call>call:" + LIGHT + "<tool_call|> Oldu.", "Tamam!  Oldu.",
         [("set_lights", {"color": [255, 0, 0], "effect": "SOLID"})]),
        ('express_emotion{emotion:<|"|>joy<|"|>,intensity:0.8,modalities:[<|"|>leds<|"|>,<|"|>a } b: c<|"|>]}', "",
         [("express_emotion", {"emotion": "joy", "intensity": 0.8, "modalities": ["leds", "a } b: c"]})]),
    ],
)
def test_the_call_is_made_and_not_said(size, text, said, calls):
    assert _streamed(text, size) == (said, calls)


@pytest.mark.parametrize("size", [1, 4, 1000])
@pytest.mark.parametrize(
    "text",
    ["evet, olur", "joy is a feeling", "Joy is a feeling.", "neutral colours suit you", "Set lights are nice {really}.", "I call: now, get it?", "Sette 5 < 6 | 7 var"],
)
def test_ordinary_sentences_stay_as_they_are(size, text):
    assert _streamed(text, size) == (text, [])


@pytest.mark.parametrize("size", [1, 4, 1000])
@pytest.mark.parametrize(
    "text, feeling, said",
    [("joy\n\nMerhaba Emir!", "joy", "Merhaba Emir!"), ("neutral", "neutral", ""), ("\nsadness \nAh.", "sadness", "Ah."),
     ("wiggling\nOldu.", "", "Oldu."), ("evet", "", "evet"), ("tamam\n", "", "tamam"), ("joy\nolur", "joy", "olur")],
)
@pytest.mark.parametrize("tools", [TOOLS, None])
def test_the_feeling_is_taken_off_the_answer(tools, text, feeling, said, size):
    reader = WrittenCalls(tools)
    heard = "".join(reader.feed(text[i : i + size]) for i in range(0, len(text), size)) + reader.finish()
    assert (reader.feeling, heard.strip(), reader.calls) == (feeling, said, [])


def test_a_lone_word_next_to_a_tool_call_is_no_answer():
    assert read_answer("wiggling", TOOLS, is_answer=False)[0] == ""
    assert read_answer("Bakıyorum.", TOOLS, is_answer=False)[0] == "Bakıyorum."


def test_the_feeling_is_known_before_the_answer_is_complete():
    reader = WrittenCalls(TOOLS)
    assert reader.feed("joy") == "" and not reader.feeling  # may become "joy is a feeling"
    assert reader.feed("\nMer") == "Mer" and reader.feeling == "joy"
    assert "joy" in feeling_rule()


def test_words_are_not_held_back_longer_than_needed():
    reader = WrittenCalls(TOOLS)
    assert reader.feed("Merhaba Emir, ") == "Merhaba Emir, "
    assert reader.feed("se") == ""  # may become set_lights
    assert reader.feed("n nasılsın?") == "sen nasılsın?"


@pytest.mark.parametrize("text", ["Bir saniye. set_lights{color:[255,0", "Bir saniye. set_lights{color:: x}",
                                  "Bir saniye. set_lights(3)", "Bir saniye. set_lights(color=__import__(1))"])
def test_a_broken_call_is_neither_run_nor_said(text):
    assert _streamed(text, 5) == ("Bir saniye.", [])


@pytest.mark.parametrize("size", [1, 4, 1000])
def test_a_tool_that_was_not_offered_is_not_read_aloud(size):
    """The user heard "robot_posture{}": the model knew the tool from its instructions, but it was not on the list."""
    reader = WrittenCalls(TOOLS, ["robot_posture"])
    text = "Peki. robot_posture{} Bekliyorum."
    said = "".join(reader.feed(text[i : i + size]) for i in range(0, len(text), size)) + reader.finish()
    assert (said, [call["function"]["name"] for call in reader.calls]) == ("Peki.  Bekliyorum.", ["robot_posture"])


@pytest.mark.parametrize("size", [1, 5, 400])
def test_a_bare_tool_name_is_a_call_and_not_the_answer(size):
    """Heard on 2026-12-27: "önünde ne görüyorsun" was answered with "ask_vlm_about_scene"."""
    for text, said in (("curiosity\nask_vlm_about_scene", ""), ("Bakayım. ask_vlm_about_scene", "Bakayım.")):
        reader = WrittenCalls(TOOLS, ["ask_vlm_about_scene", "speak"])
        spoken = "".join(reader.feed(text[i : i + size]) for i in range(0, len(text), size)) + reader.finish()
        assert spoken.strip() == said
        assert reader.calls == [{"function": {"name": "ask_vlm_about_scene", "arguments": {}}}]
    reader = WrittenCalls(TOOLS, ["speak"])
    assert reader.feed("Seninle konuşmak güzel, speak") + reader.finish() == "Seninle konuşmak güzel, speak" and not reader.calls


def test_an_answer_that_is_already_complete():
    said, reader = read_answer("joy\nPeki. " + LIGHT, TOOLS)
    assert (said, reader.feeling, len(reader.calls)) == ("Peki.", "joy", 1)


def test_only_a_silent_emotion_lets_the_words_out_at_once():
    def call(name, **arguments):
        return {"function": {"name": name, "arguments": arguments}}

    assert only_feelings([]) and only_feelings([call("express_emotion", emotion="joy")])
    assert not only_feelings([call("express_emotion", emotion="joy", text="Selam")])
    assert not only_feelings([call("express_emotion", emotion="joy"), call("get_sensor_data")])
