"""'Anahtarım nerede?' from the microphone to the spoken answer, with the camera's part played by the sim."""
from __future__ import annotations

import json
import threading
import time
from typing import Any

from tests.realtime.sim_gateway import tool_call

SEEN = {
    "ok": True, "found": True, "looked": 2, "reason": "", "remembered": [], "others": [],
    "thing": {"name": "anahtar", "place": "masanın üstünde", "near": ["bardak"], "side": "right"},
}


def test_the_question_ends_in_a_spoken_place(make_brain: Any, sim: Any) -> None:
    brain = make_brain()
    brain.agent.speech_arbiter.start()
    sim.responses["/vlm/things/find"] = SEEN
    sim.llm_script = [
        {"content": "", "tool_calls": [tool_call("find_object", name="anahtar")]},
        {"content": "Anahtarın masanın üstünde, bardağın yanında."},
    ]
    brain.start()
    try:
        sim.say("Anahtarım nerede?")
        assert sim.wait_for(lambda: "bardağın yanında" in " ".join(sim.spoken()), 8.0), sim.spoken()
    finally:
        brain.stop()
    [search] = sim.select("/vlm/things/find")
    assert search.body == {"name": "anahtar"}
    asked = [h.body for h in sim.select("/api/chat") if h.body.get("tools") and h.body.get("stream")]
    assert "find_object" in json.dumps(asked[0]["tools"])
    told = json.dumps(asked[1]["messages"], ensure_ascii=False)
    assert "I see it now" in told and "masanın üstünde" in told


def test_another_sentence_ends_the_search(make_brain: Any, sim: Any) -> None:
    agent = make_brain().agent
    agent.speech_arbiter.start()
    sim.responses["/vlm/things/find"] = SEEN
    sim.latency_s = 0.4  # it is still looking
    sim.llm_script = [{"content": "", "tool_calls": [tool_call("find_object", name="anahtar")]}, {"content": "Peki."}]
    turn = threading.Thread(target=agent.step, args=("Anahtarım nerede?",), kwargs={"language": "tr", "native_tools": True})
    turn.start()
    assert sim.wait_for(lambda: sim.select("/vlm/things/find"), 5.0)
    time.sleep(0.05)
    agent.cancel_active_turn(reason="superseded_by_new_speech")
    assert sim.wait_for(lambda: sim.select("/vlm/things/stop"), 2.0)
    turn.join(5.0)


def test_the_model_is_told_that_it_has_not_looked_yet(make_brain: Any, sim: Any) -> None:
    """Right after a search without a result the real model said "I do not see it" about the next thing, unlooked."""
    agent = make_brain().agent
    for text in ("Kupamı gördün mü?", "Bugün nasılsın bakalım?"):
        assert agent.step(text, language="tr", native_tools=True)
    first, second = [h.body["messages"][-1]["content"] for h in sim.select("/api/chat") if h.body.get("stream")][-2:]
    assert "NOT LOOKED YET" in first and first.rstrip().endswith("Kupamı gördün mü?")
    assert "NOT LOOKED YET" not in second
