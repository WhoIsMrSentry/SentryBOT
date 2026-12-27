"""Faults found in the log of 2026-12-26: "I am closing the system now" without doing it, and answers of 40 seconds."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.agent_core.config_loader import load_config
from modules.agent_core.services.agent_streaming import AgentStreamingMixin
from modules.agent_core.services.empty_promises import correction, empty_promise
from modules.agent_core.services.spoken_answer import SpokenAnswer
from modules.agent_core.services.turn_speech import TurnSpeech

FELT = [{"tool": "express_emotion", "args": {"emotion": "calm"}, "result": "shown"}]
LIGHT = [{"tool": "set_lights", "args": {}, "result": "ok"}]


@pytest.mark.parametrize("said", [
    "I am closing the system now.", "Okay, turning off the lights.", "I've turned the lights blue.", "Shutting down the system.",
    "Tamam, sistemi kapatıyorum.", "Işıkları mavi yaptım, ışıkları açtım.", "Kapanıyorum, görüşürüz!", "Fotoğrafını çektim.",
    "Merhaba! İnternette araştırıyorum.", "Seni takip ediyorum.", "İnternette arama yapıyorum.",
    "Düşük güç moduna alıyorum.", "I am entering a low-power standby mode now.", "Işıkları mavi renkte sabit yapıyorum.",
    'Işıkları kapattım ve "iyi geceler" dedim.',
])
def test_a_deed_without_a_tool_is_an_empty_promise(said) -> None:
    assert empty_promise(said, FELT)
    assert not empty_promise(said, FELT + LIGHT)


@pytest.mark.parametrize(("said", "tool"), [
    ("Bir dakika sonra çayı ocaktan alman için hatırlatıcıyı ayarladım.", "set_reminder"),
    ("Yarın sabah 7 buçukta seni uyandıracağım.", "set_reminder"), ("Tabii, hatırlatırım.", "set_reminder"),
    ("Alarmı iptal ettim.", "cancel_reminder"), ("I'll remind you at eight.", "set_reminder"),
    ("Ayşe'nin fındığa alerjisi olduğunu not ettim.", "remember_fact"), ("Bunu kesinlikle unutmayacağım.", "remember_fact"),
    ("Ankara'da oturduğunu aklımda tutacağım.", "remember_fact"), ("I've noted that.", "remember_fact"),
    ("Sesimi kıstım.", "set_volume"), ("I turned my voice down.", "set_volume"),
    ("Bunu not edeceğim.", "remember_fact"), ("Tamam, unuttum.", "forget_fact"), ("Bunu hafızamdan sildim.", "forget_fact"),
    ("Yarın hava 12 derece olacak.", "get_weather"), ("Hava şu an eksi 3 derece.", "get_weather"),
    ("Tamam, biri gelirse haber veririm.", "tell_when"), ("Ayşe gelince ona söyleyeceğim.", "tell_when"),
    ("Ayşe gelince ışıkları yeşil yapacağım.", "tell_when"), ("Tamam, sen gelince ışığı yakarım.", "tell_when"),
    ("Herkes gidince ışıkları kapatırım.", "tell_when"), ("Biri geldiğinde seni uyarırım.", "tell_when"), ("I'll let you know when somebody comes.", "tell_when"),
    ("Şu anda takip ettiğim bir şey yok.", "list_reminders"), ("Hayır, sen yokken kimse gelmedi.", "list_reminders"), ("Nobody came while you were away.", "list_reminders"),
    ("Haber vermeyi durduruyorum.", "stop_telling"), ("Tüm uyarıları durduruyorum.", "stop_telling"), ("Tamam, artık haber vermeyeceğim.", "stop_telling"),
    ("Doğum tarihin hakkında bir kaydım yok.", "search_memory"), ("Hocanın adını hatırlayamadım.", "search_memory"),
    ("I don't remember that.", "search_memory"),
    ("Dans etmeye başlıyorum.", "play_animation"), ("Takla atıyorum!", "play_animation"), ("I'm dancing now!", "play_animation"),
])
def test_only_the_right_tool_keeps_a_promise(said, tool) -> None:
    assert empty_promise(said, []) and empty_promise(said, FELT + LIGHT)
    assert not empty_promise(said, [{"tool": tool, "result": "Done."}])
    failed = [{"tool": tool, "result": "It was not done: failed, HTTP 503"}]
    assert empty_promise(said, failed) and "HTTP 503" in correction(said, failed)
    assert ("search_memory with" if tool == "search_memory" else "call it now") in correction(said, FELT + LIGHT)


@pytest.mark.parametrize(("asked", "said", "is_empty"), [
    ("beni hatırla, ben Can", "Can'ı hatırladım.", True), ("adım Mert", "Mert'i tanıdım, memnun oldum.", True),
    ("beni unutma, ben Can", "Seni hep hatırlayacağım Can.", True), ("remember me, I am Bob", "I'll remember you, Bob.", True),
    ("beni hatırla", "Seni hatırlamam için adını söyler misin?", False), ("beni hatırla", "Seni tanımıyorum, adın ne?", False),
    ("beni hatırlıyor musun", "Evet, seni hatırladım Can.", False), ("geçen yılı hatırla", "Evet, hatırladım.", False),
])
def test_remembering_somebody_needs_the_tool_only_after_an_introduction(asked, said, is_empty) -> None:
    assert bool(empty_promise(said, FELT, asked)) is is_empty
    assert not empty_promise(said, [{"tool": "remember_person", "result": "Remembered the name."}], asked)
    if is_empty:
        assert "Call remember_person now" in correction(said, FELT, asked)
        spoken = []
        speech = TurnSpeech(lambda text, _i: spoken.append(text), [], asked=asked, spoke_itself=lambda _used: False)
        speech.for_step()(said, 0)
        assert spoken == []


@pytest.mark.parametrize("said", [
    'Temel doktora gitmiş, "Doktor bey, her şeyi unutuyorum," demiş.', "Adam demiş ki: “Işığı kapattım.", 'Sonra lambayı yaktım."',
])
def test_what_somebody_else_says_is_no_promise(said) -> None:
    assert empty_promise(said, []) == ""


def test_the_robot_may_do_everything_in_a_joke() -> None:
    said = "Bir gün ışıkları kapattım, karanlıkta kaldım."
    assert empty_promise(said, FELT, "Işıklar neden kapandı?")
    assert empty_promise(said, FELT, "Bana kısa bir fıkra anlat.") == ""


def test_a_deed_whose_tool_failed_did_not_happen() -> None:
    failed = [{"tool": "play_sound", "result": {"success": False, "raw": "The sound was not played: failed, the board does not answer"}}]
    assert empty_promise("bb8 melodisini çalıyorum.", failed)
    assert not empty_promise("İnternette araştırdım.", [{"tool": "web_search", "result": "A page about robots " * 9 + "that failed"}])


@pytest.mark.parametrize("said", [
    "Biri gelirse haber veremem, kameram kapalı.", "Ayşe gelince ne söyleyeyim?", "Haberleri okumayı severim.",
    "Dans etmeyi severim.", "Ne zaman hatırlatayım?", "Ayşe'nin alerjisi olduğunu hatırlıyorum.", "Dans edemiyorum.",
    "Bu numarayı bilmiyorum.", "Hatırlatıcın yok.", "I'll keep looking.", "Seni uyandırmadım.",
    "Işıkları kapatayım mı?", "Işıkları kapatamıyorum.", "Sistemi kapatmadım.", "I can turn the lights off.", "Işıklar açık.",
    "Sana yardım etmekten mutluyum.", "Kapanmam için sistemi kapat de.", "I like the music you play.", "Seni dinliyorum.",
    "Bunu unutmadım.", "Hava soğuk, kalın giyin.", "Sesimi kısayım mı?", "Neyi unutmamı istersin?",
    "Emir beni açık kaynak olarak yaptı.", "My owner is a developer.", "",
])
def test_talk_is_not_a_deed(said) -> None:
    assert empty_promise(said, []) == ""


def _speech(used=(), **kwargs):
    said: list[str] = []
    speech = TurnSpeech(lambda text, _i: said.append(text), list(used), spoke_itself=lambda _used: False, **kwargs)
    return speech, said


def test_the_promise_waits_for_the_tool() -> None:
    used: list = []
    said: list[str] = []
    speech = TurnSpeech(lambda text, _i: said.append(text), used, spoke_itself=lambda _used: False)
    say = speech.for_step()
    for sentence in ("Elbette!", "Işıkları kapatıyorum.", "Başka bir şey?"):
        say(sentence, 0)
    speech.tools_have_run()
    assert said == ["Elbette!"], "only a face was shown so far"
    say("Işıkları kapatıyorum.", 0)
    used += LIGHT
    speech.tools_have_run()
    assert said == ["Elbette!", "Işıkları kapatıyorum."]


def test_a_long_answer_ends_with_an_offer() -> None:
    speech, said = _speech(most_words=8, offer=lambda _s: "Devam edeyim mi?")
    say = speech.for_step()
    assert say("Bir iki üç dört beş,", 0) is None
    assert say("altı yedi sekiz dokuz.", 1) is False
    assert said[-1] == speech.offered == "Devam edeyim mi?"


def test_it_does_not_ask_twice() -> None:
    speech, said = _speech(most_words=3, offer=lambda _s: "Devam edeyim mi?")
    assert speech.for_step()("Bir iki üç, devam edeyim mi?", 0) is False
    assert len(said) == 1 and speech.offered == ""


def test_how_long_an_answer_may_be() -> None:
    answer = SpokenAnswer(load_config()["agent"]["spoken_answer"])
    short, long = answer.most_words("bugün hava nasıl"), answer.most_words("bana bir masal anlat")
    assert 0 < short < long
    assert answer.most_words("devam et") == long, "the story goes on as a story"
    assert answer.most_words("ışıkları yak") == short == answer.most_words("evet, devam et")
    assert "three" not in answer.rule() and "3 short sentences" in answer.rule()
    assert answer.offer("en-US") == "Shall I go on?" and answer.offer("tr") == "Devam edeyim mi?"
    assert SpokenAnswer().most_words("x") == 0 and SpokenAnswer().rule() == ""


def test_the_model_is_stopped_when_it_is_enough() -> None:
    asked: list[str] = []

    class Robot(AgentStreamingMixin):
        llm_provider = "ollama"
        persona_stream_enabled = True
        ollama_client = SimpleNamespace()

        def _pick_runtime_model(self, model):
            return model

        def _request(self, *_a):
            return {"model": "m", "messages": []}

    def words(**_kwargs):
        for word in ("Bir cümle. ", "İki cümle. ", "Üç cümle. ", "Dört cümle. "):
            asked.append(word)
            yield {"message": {"content": word}}

    robot = Robot()
    robot.ollama_client.chat = words
    heard: list[str] = []
    out = robot._chat_maybe_stream("m", [], None, None, on_sentence=lambda s, i: heard.append(s) or (False if len(heard) == 2 else None))
    assert heard == ["Bir cümle.", "İki cümle."]
    assert out["message"]["content"] == "Bir cümle. İki cümle."
    assert len(asked) <= 3, "the rest is not written any more"
