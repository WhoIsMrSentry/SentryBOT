"""What the robot does while the computer with the language model is off."""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import pytest
import requests

from modules.agent_core.services.agent import AgentOrchestrator
from modules.agent_core.services.basic_commands import BasicCommands
from modules.agent_core.services.tools.tool_registry import ToolRegistry, get_all_tool_definitions
from modules.agent_core.services.weather import Day, NoHome

NOW = datetime(2026, 12, 27, 16, 30)


class _Tools:
    def __init__(self) -> None:
        self.used, self.answers, self.places, self.reminders = [], {}, [], []
        self.world_state = SimpleNamespace(get_state=lambda: {"battery_percent": 71.6})
        self.weather = SimpleNamespace(forecast=self._forecast, live_in=lambda place: self.places.append(place) or place)

    def execute(self, tool, args):
        self.used.append((tool, args))
        return self.answers.get(tool, "Done.")

    def known_reminders(self):
        return self.reminders

    @staticmethod
    def known_watches():
        return []

    def _forecast(self, place):
        self.places.append(place)
        if place == "Yokköy":
            raise LookupError(place)
        days = [Day(date(2026, 12, 27 + n), code, low, high, wet) for n, (code, low, high, wet) in enumerate(
            [(61, 3.0, 9.7, 95.0), (0, -0.2, 7.4, 0.0), (3, 1.0, 5.0, None)])]
        return SimpleNamespace(place=place or "Ankara", temperature=9.2, code=3, days=days)


@pytest.fixture
def tools():
    return _Tools()


@pytest.fixture
def ask(tools):
    commands = BasicCommands(tools, clock=lambda: NOW)

    def say(sentence, language="tr"):
        done = commands.answer(sentence, language)
        return done and done["text"]

    return say


@pytest.mark.parametrize(("said", "tool", "args"), [
    ("ışıkları kırmızı yap", "set_lights", {"color": "red", "effect": "SOLID"}),
    ("Işıkları kapat!", "set_lights", {"color": "off", "effect": "OFF"}),
    ("sola bak", "move_head", {"pan": 130, "tilt": 90}),
    ("başını sağa çevir", "move_head", {"pan": 50, "tilt": 90}),
    ("dans et", "play_animation", {"name": "dance"}),
    ("bana bir şarkı söyle", "play_sound", {"name": "walle"}),
    ("sesini kıs", "set_volume", {"change": "quieter"}),
    ("sesini yüzde kırk yap", "set_volume", {"percent": 40}),
    ("daha yüksek sesle konuş", "set_volume", {"change": "louder"}),
    ("dur", "move_body", {"direction": "stop"}),
    ("kapıyı açmamı 5 dakika sonra hatırlat", "set_reminder", {"text": "kapıyı aç", "in_minutes": 5}),
    ("bütün hatırlatmaları sil", "cancel_reminder", {"which": "all"}),
    ("hatırlatmaları iptal et", "cancel_reminder", {"which": "all"}),
    ("çay hatırlatmasını iptal et", "cancel_reminder", {"which": "cay"}),
    ("alarmı iptal et", "cancel_reminder", {"which": ""}),
    ("turn off the lights", "set_lights", {"color": "off", "effect": "OFF"}),
    ("remind me in 5 minutes to call mom", "set_reminder", {"text": "call mom", "in_minutes": 5}),
])
def test_uses_the_same_tools_as_the_model(ask, tools, said, tool, args) -> None:
    assert ask(said) and tools.used == [(tool, args)]


@pytest.mark.parametrize("said", [
    "ışıkları kapatma", "sesini kısma", "dans etme", "beni uyandırma", "bana hatırlatma", "alarmı iptal etme",  # forbidden
    "yarın ışıkları aç", "10 dakika sonra sesini kıs", "her akşam ışıkları kapat",  # for later: nobody would do it
    "toplantım iptal oldu", "hangi dağ daha yüksek", "sesin çok güzel", "maç saat kaçta", "tarih nedir", "dansı sever misin",
    "Atatürk kimdir", "bana bir hikaye anlat", "bugün hava çok güzeldi", "sence hava kirliliği nasıl azalır", "ileri git",
    "dur bakalım ne diyorsun", "koltukta oturuyorum", "",
])
def test_what_it_leaves_alone(ask, tools, said) -> None:
    assert ask(said) is None and tools.used == [] and tools.places == []


def test_time_date_and_battery(ask, tools) -> None:
    assert ask("saat kaç") == "Saat 16:30." and ask("what time is it", "en") == "It is 16:30."
    assert ask("bugün günlerden ne") == "Bugün 27 Aralık Pazar."
    assert ask("what is the date today", "en") == "Today is Sunday, December 27."
    assert ask("pilin ne kadar") == "Pilim yüzde 72."
    tools.world_state.get_state = lambda: {}
    assert ask("pilin ne kadar") == "Pilimin ne kadar dolu olduğunu bilmiyorum."
    tools.world_state.get_state = lambda: {"power_source": "adapter"}
    assert ask("pilin ne kadar") == "Şu an prize takılıyım, pili kullanmıyorum."


@pytest.mark.parametrize(("said", "place"), [
    ("bugün hava nasıl", ""), ("yarın hava nasıl olacak", ""), ("hafta sonu hava nasıl", ""), ("akşama yağmur yağacak mı", ""),
    ("dışarıda hava nasıl", ""), ("Ankara'da yarın hava nasıl", "Ankara"), ("Yarın Kadıköy'de yağmur var mı", "Kadıköy"),
    ("İzmir Karşıyaka'da hava nasıl", "İzmir Karşıyaka"), ("Paris'e yağmur yağacak mı", "Paris"), ("trabzonda hava nasıl", "trabzon"),
    ("what is the weather in New York today", "New York"), ("will it rain in the morning", ""),
])
def test_the_place_of_the_weather(ask, tools, said, place) -> None:
    ask(said)
    assert tools.places == [place]


def test_weather_words(ask, tools) -> None:
    assert ask("hava nasıl") == "Ankara: şu an 9 derece, kapalı. Bugün en az 3, en çok 10 derece, yağış ihtimali yüzde 95."
    assert ask("yarın hava nasıl") == "Ankara, yarın: açık, 0 ile 7 derece arası, yağış ihtimali yüzde 0."
    assert ask("salı günü hava nasıl") == "Ankara, Salı: kapalı, 1 ile 5 derece arası."
    assert ask("will it rain tomorrow", "en") == "Ankara, Monday: clear sky, 0 to 7 degrees, 0 percent chance of rain."
    assert ask("perşembe günü hava nasıl") == "O gün için henüz tahminim yok."
    assert ask("Yokköy'de hava nasıl") == "Böyle bir yer bulamadım."


def test_weather_without_a_home_or_the_internet(ask, tools) -> None:
    def fails(error):
        def forecast(_place):
            raise error
        return forecast

    tools.weather.forecast = fails(NoHome())
    assert "yaşıyorum" in ask("hava nasıl")
    assert ask("Trabzon'da yaşıyorum") == "Tamam, hava durumu için Trabzon aklımda." and tools.places == ["Trabzon"]
    tools.weather.forecast = fails(requests.ConnectionError("no"))
    assert ask("hava nasıl") == "İnternete de ulaşamıyorum, hava durumuna bakamadım."


def test_says_when_it_did_not_work(ask, tools) -> None:
    tools.answers = {name: "It was not done: failed, the board does not answer" for name in ("move_head", "play_animation", "set_reminder")}
    assert "çeviremiyorum" in ask("sola bak") and "edemiyorum" in ask("dans et")
    assert "kuramadım" in ask("10 dakika sonra çayı hatırlat") and "kuramadım" in ask("yarın hatırlat")


def test_reminders(ask, tools) -> None:
    assert ask("hatırlatmalarım neler") == "Kurulu hatırlatma yok."
    tools.reminders = [
        {"id": "1", "text": "çayı al", "when": "2026-12-28 08:00", "every_day": False},
        {"id": "2", "text": "", "when": "2026-12-27 20:00", "every_day": True},
    ]
    assert ask("alarmım var mı") == "Kurulu olanlar: çayı al, yarın 08:00; zamanlayıcı, her gün 20:00."
    assert ask("on dakika sonra çayı almamı hatırlat") == "Tamam, kurdum: 10 dakika sonra, “çayı al”."


@pytest.mark.parametrize(("kept", "said"), [
    ("hava durumunu söyle", "Ankara: şu an 9 derece"), ("bugün hava nasıl olacak", "Ankara: şu an 9 derece"), ("saati söyle", "Saat 16:30."),
    ("ilacını iç", ""), ("şemsiyeni al", ""), ("yağmurluğunu unutma", ""), ("ışıkları kapat", ""), ("pilleri değiştir", ""),
])
def test_only_a_kept_question_is_answered(tools, kept, said) -> None:
    """A reminder to switch off the lights is for the person, not for the robot."""
    answer = BasicCommands(tools, clock=lambda: NOW).look_up(kept, "tr")
    assert answer.startswith(said) if said else answer == ""
    assert not tools.used


def test_every_command_uses_a_tool_that_exists() -> None:
    offered = {schema["function"]["name"]: schema["function"]["parameters"] for schema in get_all_tool_definitions()}
    commands = BasicCommands(None)
    for rule in commands.data["commands"]:
        assert callable(getattr(commands, f"_{rule['do']}")) and rule["tr"] and rule["en"]
        if rule["do"] == "tool":
            assert callable(getattr(ToolRegistry, rule["tool"])) and set(rule["args"]) <= set(offered[rule["tool"]]["properties"])


class _Agent(AgentOrchestrator):
    def __init__(self, commands) -> None:  # only what the end of a turn needs
        self.basic_commands, self.kept = commands, []
        self.speech_arbiter = SimpleNamespace(_speak_fn=None)

    def _finalize_turn_memory(self, prompt, final_text, dialogue_entry, *_, **__) -> None:
        self.kept.append(dialogue_entry)


def test_a_computer_that_was_just_off_is_not_asked_again() -> None:
    agent = _Agent(None)
    assert not agent._model_was_just_gone()
    agent._mark_ollama_unavailable("no route to host")
    assert agent._model_was_just_gone()
    agent._ollama_unavailable_until -= 120
    assert not agent._model_was_just_gone()
    agent._mark_ollama_unavailable("no route to host")
    agent._ollama_unavailable_until, agent._ollama_unavailable_reason = 0.0, ""  # it answered
    assert not agent._model_was_just_gone()


def test_only_a_sure_standing_order_goes_past_the_model(tools) -> None:
    agent = _Agent(BasicCommands(tools, clock=lambda: NOW))
    companion = "\n\n[CompanionContext speaker=Ada] trust=high"
    assert agent._is_standing_order("Ayşe gelince ışığı yak" + companion)
    for said in ("Işığı yak", "Biri gelirse haber ver", "Ayşe gelince ışığı yakma", "Ayşe gelince ne yaparsın?", "Merhaba"):
        assert not agent._is_standing_order(said + companion), said
    assert not _Agent(None)._is_standing_order("Ayşe gelince ışığı yak")


def test_the_answer_of_a_turn(tools) -> None:
    agent, spoken = _Agent(BasicCommands(tools, clock=lambda: NOW)), []
    said = "saat kaç\n\n[CompanionContext speaker=Ada] trust=high"
    out = agent._try_basic_command(said, "tr", "t1", {"spoken": 0}, lambda text, index: spoken.append(text))
    assert out["text"] == "Saat 16:30." and spoken == ["Saat 16:30."] and out.get("ok", True) and agent.kept
    assert agent._try_basic_command("Atatürk kimdir", "tr", "t2", {"spoken": 0}, None) is None
    tools.execute = None  # a broken tool must not break the turn
    assert agent._try_basic_command("dans et", "tr", "t3", {"spoken": 0}, None) is None
