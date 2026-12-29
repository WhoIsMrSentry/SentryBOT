"""The talk the model gets back: long, never cut in the middle, and still there after a restart."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.agent_core.config_loader import load_config
from modules.agent_core.services import agent_history
from modules.agent_core.services.agent_history import EARLIER, AgentHistoryMixin, HistoryRoom, earlier_words, for_the_model


class Robot(AgentHistoryMixin):
    def __init__(self, persona: str = "sentry", **room) -> None:
        self.active_persona = persona
        self._init_chat_history({"history": room})

    def talk(self, said: str, answer: str = "Tamam.", **more) -> None:
        self._append_history("user", said, **more)
        self._append_history("assistant", answer)

    def sees(self) -> str:
        """Everything the model reads about this talk."""
        history = self._get_history_snapshot()
        return earlier_words(history) + "\n".join(str(msg["content"]) for msg in for_the_model(history))


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(at=1_800_000_000.0)
    monkeypatch.setattr(agent_history.time, "time", lambda: now.at)
    return now


def test_a_dozen_questions_stay_word_by_word():
    robot = Robot()
    robot.talk("Sunumum cuma günü saat üçte, B blokta.", "Not aldım.")
    for index in range(12):
        robot._append_history("user", f"Soru {index}: bana kısaca bir şey anlatır mısın?")
        robot._append_history("assistant", "", tool_calls=[{"function": {"name": "express_emotion", "arguments": {"e": "joy"}}}])
        robot._append_history("tool", "ok", tool_name="express_emotion")
        robot._append_history("assistant", "Bu cevap üç cümle kadar uzun. " * 4)
    history = robot._get_history_snapshot()
    assert history[0] == {"role": "user", "content": "Sunumum cuma günü saat üçte, B blokta."}
    assert not earlier_words(history)


def test_what_a_person_said_outlives_the_full_text():
    robot = Robot(chars=1000, earlier_chars=300)
    robot.talk("Sunumum cuma günü saat üçte.", "Anladım, cuma günü saat üç. " * 5)
    for index in range(6):
        robot.talk(f"Bir de şunu anlatayım, numara {index}.", "Uzun bir cevap. " * 15)
    history = robot._get_history_snapshot()
    assert "- Sunumum cuma günü saat üçte." in earlier_words(history) and "Anladım, cuma" not in robot.sees()
    assert history[0]["role"] == EARLIER and history[1]["role"] == "user" and history[-1]["role"] == "assistant"
    assert sum(len(msg["content"]) for msg in history[1:]) <= 1000
    for index in range(30):
        robot.talk(f"Yeni bir konu daha, numara {index}.", "Uzun bir cevap. " * 15)
    assert len(robot._get_history_snapshot()[0]["content"]) <= 300 and "Sunumum" not in robot.sees()


def test_the_start_of_the_prompt_changes_rarely():
    """Ollama reads only what is new, as long as everything before it is the same."""
    robot, starts = Robot(chars=2000), []
    for index in range(40):
        robot.talk(f"Soru numara {index} burada", "Cevap burada. " * 8)
        starts.append(str(robot._get_history_snapshot()[:2]))
    assert len(set(starts)) <= 6


def test_old_tool_results_go_first():
    robot = Robot(chars=600)
    for index in range(4):
        robot._append_history("user", f"Hava nasıl, {index}. kez soruyorum")
        robot._append_history("assistant", "", tool_calls=[{"function": {"name": "get_weather", "arguments": {}}}])
        robot._append_history("tool", f"sonuç {index} " * 14, tool_name="get_weather")
        robot._append_history("assistant", f"Güneşli, {index}.")
    seen = robot.sees()
    assert "Güneşli, 3." in seen and "sonuç 3" in seen and "sonuç 0" not in seen
    history = robot._get_history_snapshot()
    calls = sum(bool(msg.get("tool_calls")) for msg in history)
    assert calls == sum(msg["role"] == "tool" for msg in history) and calls <= 2


def test_what_happened_is_not_what_somebody_said():
    robot = Robot(chars=400)
    robot.talk("Birisi odaya girdi ve bekliyor", "Hoş geldin. " * 10, event=True)
    robot.talk("Benim adım Ayşe, yeni geldim", "Merhaba. " * 20)
    robot.talk("Bugün hava çok güzeldi", "Evet. " * 40)
    robot.talk("Peki yarın ne yapalım", "Bilmem. " * 30)
    assert "Benim adım Ayşe" in robot.sees() and "Birisi odaya" not in robot.sees()


def test_the_model_learns_that_time_has_passed(clock):
    robot = Robot()
    robot.talk("Sunumum birazdan başlıyor")
    clock.at += 60
    robot.talk("Dosyayı arıyorum")
    clock.at += 3 * 3600
    robot._append_history("user", "Geldim, çok iyi geçti")
    assert "later" not in robot.chat_history[2]
    assert for_the_model(robot._get_history_snapshot())[-1] == {"role": "user", "content": "[3 hours later]\nGeldim, çok iyi geçti"}


def test_a_talk_goes_on_after_a_restart(tmp_path, clock):
    room = {"path": str(tmp_path / "talk.json"), "keep_h": 12}
    robot = Robot(**room)
    robot.talk("Kedimin adı Zeytin")
    robot._append_history("user", "Peki sence")  # the robot was switched off before it answered
    robot._close_history()
    clock.at += 2 * 3600
    again = Robot(**room)
    assert [msg["content"] for msg in again.chat_history] == ["Kedimin adı Zeytin", "Tamam."]
    again._append_history("user", "Adı neydi?")
    assert again.chat_history[-1]["later"] == "2 hours later"
    again._close_history()
    clock.at += 13 * 3600
    assert Robot(**room).chat_history == []


def test_every_persona_has_its_own_talk_after_a_restart(tmp_path):
    from modules.agent_core.services.agent_persona import AgentPersonaMixin

    class WithPersonas(Robot, AgentPersonaMixin):
        pass

    room = {"path": str(tmp_path / "talk.json")}
    robot = WithPersonas(**room)
    robot.talk("Bunu Sentry'ye söyledim")
    robot._sync_persona_history("glados")
    robot.active_persona = "glados"
    robot.talk("Bunu GLaDOS'a söyledim")
    robot._close_history()
    again = WithPersonas("glados", **room)
    assert "GLaDOS'a" in again.sees() and "Sentry'ye" not in again.sees()
    again._sync_persona_history("sentry")
    assert "Sentry'ye" in again.sees()


@pytest.mark.parametrize("broken", ["{nonsense", '{"sentry": 5}', '{"sentry": {"at": "x", "messages": []}}', '{"sentry": {"at": 9e9, "messages": [1]}}'])
def test_a_broken_file_is_an_empty_talk(tmp_path, broken):
    path = tmp_path / "talk.json"
    path.write_text(broken, encoding="utf-8")
    robot = Robot(path=str(path))
    assert robot.chat_history == []
    robot.talk("Yine buradayım")
    robot._close_history()
    assert "Yine buradayım" in path.read_text(encoding="utf-8")


def test_what_is_forgotten_leaves_every_talk(tmp_path):
    erased = SimpleNamespace(same=lambda text: "kahve" in text.lower(), left=())
    path = tmp_path / "talk.json"
    robot = Robot(path=str(path))
    robot._persona_histories["glados"] = [{"role": "user", "content": "Kahve severim"}, {"role": "assistant", "content": "Peki"}]
    robot._set_history([{"role": EARLIER, "content": "Kahve içerim\nKedim var evde"}, *robot.chat_history])
    robot.talk("Kahveyi şekersiz içerim")
    robot.talk("Yarın hava güzel")
    robot._append_history("user", "Kahve işini unut")
    robot._forget_in_history(erased)
    robot._close_history()
    assert "ahve" not in path.read_text(encoding="utf-8") and "ahve" not in robot.sees()
    assert "Kedim var evde" in robot.sees() and "Yarın hava güzel" in robot.sees() and "[It is deleted.]" in robot.sees()


def test_the_settings_are_there_and_fit_the_window():
    cfg = load_config()["agent"]
    room = HistoryRoom.of(cfg["history"])
    assert room.path and (room.chars + room.earlier_chars) / 2.5 < cfg["num_ctx"] / 2
