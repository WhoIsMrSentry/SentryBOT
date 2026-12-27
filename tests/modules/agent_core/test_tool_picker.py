"""Only the tools a question can need are offered to the LLM, and no request may lose the one it needs."""
from __future__ import annotations

from typing import List

import pytest

from modules.agent_core.services.tool_picker import FIND_TOOL, ToolPicker
from modules.agent_core.services.tools.tool_registry import ToolRegistry, get_all_tool_definitions

SCHEMAS = [s for s in get_all_tool_definitions() if hasattr(ToolRegistry, s["function"]["name"])]


def _names(schemas: List[dict]) -> List[str]:
    return [s["function"]["name"] for s in schemas]


@pytest.fixture
def picker() -> ToolPicker:
    return ToolPicker({"max_offered": 12})


@pytest.mark.parametrize(
    ("said", "needed"),
    [
        ("Işıkları kırmızı yap", "set_lights"),
        ("turn the lights blue", "set_lights"),
        ("burası çok karanlık", "set_lights"),
        ("Kafanı sola çevir", "move_head"),
        ("yukarı bak", "move_head"),
        ("İleri git", "move_body"),
        ("biraz geri çekil", "move_body"),
        ("otur bakalım", "robot_posture"),
        ("ayağa kalk", "robot_posture"),
        ("Kulaklarını oynat", "move_ears"),
        ("Lazeri aç", "control_laser"),
        ("Ne görüyorsun?", "describe_scene"),
        ("what do you see", "describe_scene"),
        ("elimde ne var", "ask_vlm_about_scene"),
        ("Şu yazıyı oku", "read_text_ocr"),
        ("Yüzümü kaydet, ben Ayşe", "register_face"),
        ("Beni takip et", "start_owner_follow"),
        ("takibi bırak", "stop_follow"),
        ("Benim adım Ali, bunu unutma", "remember_fact"),
        ("dün ne konuşmuştuk", "search_memory"),
        ("Şarjın ne kadar?", "get_sensor_data"),
        ("önünde engel var mı", "get_sensor_data"),
        ("İnternetten dolar kurunu araştır", "web_search"),
        ("bugün hava nasıl olacak", "web_search"),
        ("who won the match yesterday", "web_search"),
        ("Ekrana merhaba yaz", "print_to_lcd"),
        ("Bana bir kedi resmi çiz", "generate_display_image"),
        ("Mutfağa git", "pathfind"),
        ("şu an neredesin", "get_location"),
        ("GLaDOS moduna geç", "set_persona"),
        ("müzik çal", "play_sound"),
        ("bip sesi çıkar", "play_buzzer"),
        ("Son okutulan kart hangisi", "get_last_rfid"),
        ("Mutlu ol", "express_emotion"),
        ("Ahmet hakkında ne biliyorsun", "search_social_memory"),
        ("Ahmet benim kardeşim", "remember_person"),
        ("Dans et", "play_animation"),
        ("bana bir numara göster", "play_animation"),
        ("do a trick", "play_animation"),
        ("20 dakika sonra ilacımı hatırlat", "set_reminder"),
        ("yarın sabah yedide beni uyandır", "set_reminder"),
        ("5 dakikalık zamanlayıcı kur", "set_reminder"),
        ("remind me to call mum tomorrow", "set_reminder"),
        ("hangi alarmlar kurulu", "list_reminders"),
        ("ilaç hatırlatmasını iptal et", "cancel_reminder"),
        ("biri gelirse haber ver", "tell_when"),
        ("Ayşe gelince ona anahtarın masada olduğunu söyle", "tell_when"),
        ("artık haber verme", "stop_telling"),
        ("sadece tanımadığın biri için olanı iptal et", "stop_telling"),
        ("vazgeçtim, onu iptal et", "cancel_reminder"),
        ("şu an neleri takip ediyorsun", "list_reminders"),
        ("ben yokken biri geldi mi", "list_reminders"),
        ("let me know when the parcel comes", "tell_when"),
        ("son haberleri oku", "fetch_webpage"),
        ("Sesini kıs", "set_volume"),
        ("biraz daha yüksek sesle konuş", "set_volume"),
        ("speak louder please", "set_volume"),
        ("yarın hava nasıl olacak", "get_weather"),
        ("şemsiye alayım mı", "get_weather"),
        ("will it rain tomorrow", "get_weather"),
        ("bunu unut", "forget_fact"),
        ("kahveyle ilgili söylediğimi sil", "forget_fact"),
        ("forget what I told you about my job", "forget_fact"),
    ],
)
def test_the_needed_tool_is_offered(picker: ToolPicker, said: str, needed: str) -> None:
    offered = _names(picker.pick(said, SCHEMAS))
    assert needed in offered
    assert len(offered) <= 12


def test_small_talk_always_gets_the_same_short_list(picker: ToolPicker) -> None:
    lists = [_names(picker.pick(t, SCHEMAS)) for t in ("Nasılsın?", "Bana bir hikaye anlat", "tell me a joke")]
    assert lists[0] == lists[1] == lists[2]
    assert len(lists[0]) <= 8
    assert lists[0][-1] == FIND_TOOL


def test_the_short_list_stays_at_the_front(picker: ToolPicker) -> None:
    core = _names(picker.pick("Nasılsın?", SCHEMAS))
    assert _names(picker.pick("Lazeri aç", SCHEMAS))[: len(core)] == core


def test_a_follow_up_keeps_the_tools_of_the_question_before(picker: ToolPicker) -> None:
    picker.pick("Kafanı sola çevir", SCHEMAS)
    assert "move_head" in _names(picker.pick("biraz daha", SCHEMAS))


def test_the_list_only_changes_when_something_new_is_needed(picker: ToolPicker) -> None:
    lights = picker.pick("Işıkları kırmızı yap", SCHEMAS)
    assert picker.pick("Bugün nasılsın, neler yaptın?", SCHEMAS) == lights
    for said in ("Lazeri aç", "Kafanı sola çevir", "Mutfağa git", "Ekrana merhaba yaz", "müzik çal"):
        offered = _names(picker.pick(said, SCHEMAS))
        assert len(offered) <= 12
    assert "play_sound" in offered and "set_lights" not in offered


def test_the_model_can_ask_for_a_missing_tool(picker: ToolPicker) -> None:
    offered = picker.pick("Nasılsın?", SCHEMAS)
    wider = _names(picker.find("point the laser at the wall", offered, SCHEMAS))
    assert "control_laser" in wider
    assert set(_names(offered)) <= set(wider)


def test_an_unknown_wish_opens_the_whole_box(picker: ToolPicker) -> None:
    wider = _names(picker.find("qwertz", picker.pick("Nasılsın?", SCHEMAS), SCHEMAS))
    assert set(_names(SCHEMAS)) <= set(wider)


def test_the_search_is_gone_once_nothing_is_left_to_find(picker: ToolPicker) -> None:
    everything = picker.find("qwertz", picker.pick("Nasılsın?", SCHEMAS), SCHEMAS)
    assert FIND_TOOL not in _names(everything)
    assert picker.find("qwertz", everything, SCHEMAS) == everything


def test_a_small_set_is_passed_on_unchanged(picker: ToolPicker) -> None:
    few = SCHEMAS[:5]
    assert picker.pick("Lazeri aç", few) == few


def test_tools_of_connected_servers_are_found_by_their_words(picker: ToolPicker) -> None:
    calendar = {
        "type": "function",
        "function": {"name": "mcp__home__calendar_events", "description": "List calendar events of the day", "parameters": {}},
    }
    offered = _names(picker.pick("what is on my calendar", SCHEMAS + [calendar]))
    assert "mcp__home__calendar_events" in offered
    assert "mcp__home__calendar_events" not in _names(ToolPicker().pick("Lazeri aç", SCHEMAS + [calendar]))
