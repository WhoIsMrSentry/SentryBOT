""""What is in my hand?": the robot looks before the model answers, and it does not look because of any other sentence."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.agent_core.services.agent_turn import AgentTurnMixin
from modules.agent_core.services.look_first import ASK_TOOL, SEEN_ALREADY, LookFirst
from modules.agent_core.services.seeing_question import asks_about_the_picture

LOOK = """Ekranda başka ne var? | Sağımda ne var? | Elimdeki ne? | Bu ne? | Bu cihaz ne? | Şu anda ekranda ne var? |
Arkamda ne var? | Elimde ne tutuyorum? | Masanın üstünde neler var? | Şu ne? | Bu ne renk? | Bunun rengi ne? |
Tişörtüm ne renk? | Gömleğim ne renk? | Ne giyiyorum? | Etrafımda neler var? | Odada başka biri var mı? |
Ne görüyorsun? | Beni görüyor musun? | Duvarda ne asılı? | Duvar ne renk? | Peki solumda? | Kaç parmak gösteriyorum? |
Nasıl görünüyorum? | Kameradaki kim? | Sağ elimde ne var? | Koltukta oturan kim? | Çevrendeki eşyaları say. |
SAĞIMDA NE VAR | Ne giyiyorlar, anlat bakalım | Yan tarafımda bir şey var mı? | Şu köşede duran ne? |
What am I holding? | What is this? | What's on my left? | What do you see? | Is there anything behind me?"""
OTHER = """Bu ne demek? | Bu ne zaman oldu? | Ne var ne yok? | Bugün hava nasıl? | Elimde çok iş var. |
Burada ne yapıyorsun? | Ekranına kalp çiz. | Senin ekranında ne var? | OLED ekranda ne yazıyor? | Bugün ne giysem? |
En sevdiğim renk ne? | Senin gözlerin ne renk? | Adın ne? | Anahtarım nerede? | Sağa bak. | Bir masal anlat |
Dolapta süt kalmadı, hatırlat. | Televizyonda ne var? | Kafamda bir fikir var. | Bu fikir nasıl? | Kim kazandı maçı? |
Rüyanda ne gördün? | Yemekte ne vardı? | Köşede yeni bir kafe açılmış. | Yanımda kal. | Yarın okulda sınav var mı? |
What does this mean? | What is your name? | What is that supposed to mean?"""


def _split(words):
    return [part.strip() for part in words.replace("\n", " ").split("|")]


@pytest.mark.parametrize("sentence", _split(LOOK))
def test_these_can_only_be_answered_by_looking(sentence):
    assert asks_about_the_picture(sentence)


@pytest.mark.parametrize("sentence", _split(OTHER))
def test_these_have_nothing_to_do_with_the_camera(sentence):
    assert not asks_about_the_picture(sentence)


def _meant(sureness, tool=ASK_TOOL):
    return SimpleNamespace(suggested_tool=tool, module_confidence=sureness)


def test_a_sentence_no_pattern_knows_counts_when_its_meaning_is_clear():
    eyes, words = LookFirst({"sure_from": 0.7}), "Sana gösterdiğim şey ne?"
    assert not asks_about_the_picture(words)
    assert eyes.is_wanted(words, _meant(0.9)) and not eyes.is_wanted(words, _meant(0.6))
    assert not eyes.is_wanted(words, _meant(0.9, "find_object")) and not eyes.is_wanted(words, None)
    assert not LookFirst({"enabled": False}).is_wanted("Bu ne?", _meant(0.9))


class Turn(AgentTurnMixin):
    _last_system1_fast_path_decision = None

    def __init__(self, words):
        self._turn_words, self.look_first, self.ran = (words, ""), LookFirst(), []
        self.tool_registry = SimpleNamespace(execute=self._execute)

    def _execute(self, name, args, **_kwargs):
        self.ran.append((name, args))
        return f"{name} ran"


def test_it_looks_before_the_model_is_asked():
    turn, messages, executed = Turn("Elimde ne var?"), [{"role": "user", "content": "Elimde ne var?"}], []
    turn._look_before_answering(messages, executed, True)
    question, call, seen = messages
    assert call["tool_calls"][0]["function"] == {"name": ASK_TOOL, "arguments": {"question": "Elimde ne var?"}}
    assert seen == {"role": "tool", "name": ASK_TOOL, "content": f"{ASK_TOOL} ran"}
    assert [entry["tool"] for entry in executed] == [ASK_TOOL]
    tools = [{"function": {"name": name}} for name in (ASK_TOOL, "describe_scene", "speak")]
    assert turn.look_first.without_looking(tools) == tools[2:]
    assert turn._use_tool(ASK_TOOL, {}, None, [], 0) == (SEEN_ALREADY, {}, False)  # it does not look a second time
    assert turn._use_tool("speak", {}, None, [], 0)[0] == "speak ran"


@pytest.mark.parametrize(("words", "asked"), [("Bana bir masal anlat", True), ("Elimde ne var?", False)])
def test_talk_and_the_robots_own_thoughts_need_no_look(words, asked):
    turn, messages = Turn(words), []
    turn.look_first.looked = True  # from the turn before
    turn._look_before_answering(messages, [], asked)
    assert not messages and not turn.ran and not turn.look_first.looked


@pytest.mark.parametrize(("reply", "said"), [
    ({"ok": True, "text": "Soran kişinin elinde: fincan."}, "fincan"),
    ({"ok": False, "text": "Ortam çok karanlık."}, "failed, Ortam çok karanlık."),
])
def test_the_tool_tells_what_is_there_or_why_it_failed(reply, said):
    from modules.agent_core.services.tools.vision_tools import VisionToolsMixin

    tools = object.__new__(VisionToolsMixin)
    tools.vlm_ask_timeout_s = 5
    asked, tools.heard = [], "Elimde ne var?"
    tools._http = SimpleNamespace(
        post=lambda _path, json_data, **_k: (asked.append(json_data), SimpleNamespace(status_code=200, json=lambda: reply))[1]
    )
    assert said in tools.ask_vlm_about_scene()  # the small model often leaves the question out
    assert asked == [{"question": "Elimde ne var?"}]
