"""'Anahtarım nerede?' reaches the camera, and the answer tells what was seen, when, and what is not known."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.agent_core.services import system1_rules
from modules.agent_core.services.tool_picker import ToolPicker, sounds_like_a_search
from modules.agent_core.services.tools import find_tools
from modules.agent_core.services.tools.find_tools import FindToolsMixin
from modules.agent_core.services.tools.tool_registry import ToolRegistry, get_all_tool_definitions

SCHEMAS = [s for s in get_all_tool_definitions() if hasattr(ToolRegistry, s["function"]["name"])]


@pytest.mark.parametrize("said", [
    "Anahtarım nerede?", "gözlüğümü bulamıyorum", "telefonumu gördün mü", "kumandayı kaybettim", "cüzdanım nereye gitti",
    "where are my keys", "I lost my phone", "kitabımı arıyorum, yardım et",
])
def test_the_search_is_offered_when_something_is_missing(said):
    offered = [s["function"]["name"] for s in ToolPicker({"max_offered": 12}).pick(said, SCHEMAS)]
    assert "find_object" in offered


def _ask(monkeypatch, reply, told=(), status=200):
    sent = []

    def post(path, json_data=None, timeout=None, **_kwargs):
        sent.append((path, json_data))
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(status_code=status, json=lambda: reply)

    world = SimpleNamespace(recall=lambda *_a, **_k: {"items": list(told)})
    monkeypatch.setattr(find_tools, "get_world_memory", lambda: world)
    tools = FindToolsMixin()
    tools._http, tools.vlm_ask_timeout_s = SimpleNamespace(post=post), 22
    return tools.find_object("anahtar"), sent


def test_a_thing_it_sees_now(monkeypatch):
    thing = {"name": "anahtar", "place": "masanın üstünde", "near": ["bardak"], "side": "right"}
    text, sent = _ask(monkeypatch, {"ok": True, "found": True, "looked": 1, "thing": thing, "remembered": []})
    assert sent == [("vlm/things/find", {"name": "anahtar"})]
    assert "see it now" in text and "masanın üstünde" in text and "bardak" in text and "my right" in text


def test_a_thing_it_only_remembers_comes_with_the_time(monkeypatch):
    known = {"name": "siyah anahtar", "place": "rafta", "near": [], "ago_s": 7300}
    text, _sent = _ask(monkeypatch, {"ok": True, "found": False, "looked": 3, "remembered": [known]})
    assert "do not see" in text and "siyah anahtar" in text and "rafta" in text and "2 hours ago" in text


def test_a_thing_it_never_saw(monkeypatch):
    text, _sent = _ask(monkeypatch, {"ok": True, "found": False, "looked": 3, "remembered": []})
    assert "do not see" in text and "never seen" in text


@pytest.mark.parametrize("reply", [
    {"ok": False, "found": False, "reason": "no_answer", "looked": 0, "remembered": []}, ConnectionError("no gateway"),
])
def test_it_admits_that_it_cannot_look(monkeypatch, reply):
    text, _sent = _ask(monkeypatch, reply)
    assert "cannot look" in text and "do not see" not in text


def test_what_a_person_told_it_is_part_of_the_answer(monkeypatch):
    import time

    told = [
        {"name": "yedek_anahtar", "summary": "Yedek anahtar çekmecede.", "source": "agent_tool", "last_seen": time.time() - 90000},
        {"name": "kahve", "summary": "Emir kahveyi sütlü sever.", "source": "agent_tool", "last_seen": time.time()},
        {"name": "speech", "summary": "Anahtarım nerede acaba?", "source": "audio", "last_seen": time.time()},
    ]
    text, _sent = _ask(monkeypatch, {"ok": True, "found": False, "looked": 3, "remembered": []}, told)
    assert "çekmecede" in text and "1 day ago" in text and "sütlü" not in text and "acaba" not in text


def test_a_stopped_question_stops_the_search_too(monkeypatch):
    posted = []
    tools = FindToolsMixin()
    tools.vlm_ask_timeout_s = 22
    tools._http = SimpleNamespace(post=lambda path, **_k: posted.append(path) or SimpleNamespace(status_code=500))
    tools.stop_searching()
    assert posted == []  # nothing is being searched
    monkeypatch.setattr(find_tools, "get_world_memory", lambda: None)
    post = tools._http.post

    def interrupted(path, **kwargs):
        if path.endswith("/find"):
            tools.stop_searching()
        return post(path, **kwargs)

    tools._http = SimpleNamespace(post=interrupted)
    tools.find_object("anahtar")
    assert posted == ["vlm/things/stop", "vlm/things/find"]


@pytest.mark.parametrize("said", [
    "gözlüğümü bulamıyorum", "gözlüğüm kayıp", "telefonumu gördün mü", "kumandayı kaybettim", "kırmızı kalemim nerede",
    "çantamı bulur musun", "where are my keys", "where's my phone",
])
def test_the_fast_layer_never_guesses_a_command_from_it(said):
    """By similarity alone "gözlüğümü bulamıyorum" was a light command ("gözlerim kamaştı, ışığı azalt")."""
    decision = system1_rules.classify(said)
    assert decision is not None and not decision.is_direct_command
    assert decision.suggested_tool == "find_object"


@pytest.mark.parametrize("said", [
    "neredesin", "nereye gidiyorsun", "Where are you from?", "fındık sever misin", "bulut ne renk", "ışıkları aç", "Nasılsın?",
])
def test_other_sentences_are_no_search(said):
    decision = system1_rules.classify(said)
    assert not sounds_like_a_search(said)
    assert decision is None or decision.suggested_tool != "find_object"
