"""A tool says "done" only when the module or the board did it."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.agent_core.services.introductions import (
    asks_who_they_are, is_in_front, may_introduce_somebody, who_is_asking,
)
from modules.agent_core.services.tool_progress import tool_result_succeeded
from modules.agent_core.services.tools import ToolRegistry
from modules.agent_core.services.tools.hardware_tools import HardwareToolsMixin
from modules.agent_core.services.tools.tool_schemas import get_all_tool_definitions
from modules.agent_core.services.tools.vision_tools import VisionToolsMixin


class Robot(HardwareToolsMixin, VisionToolsMixin):
    def __init__(self, camera=None, board=None) -> None:
        answer, self.asked = SimpleNamespace(status_code=200, json=lambda: camera), []
        self._http = SimpleNamespace(post=lambda _path, json_data=None, **_k: self.asked.append(json_data) or answer)
        self.client = SimpleNamespace(arduino_request=lambda *_a, **_k: board, play_sound=lambda _name: board)


@pytest.mark.parametrize(
    ("tool", "args", "refusal"),
    [
        ("update_person_relationship", ("x1", "family"), {"ok": False, "error": "person not found"}),
        ("remember_person", ("Ayşe",), {"ok": False, "error": "no_store"}),
        ("focus_person", ("Ayşe",), {"ok": False, "error": "person_not_visible"}),
        ("focus_person", ("Ayşe",), {"ok": False, "head": {"ok": False, "reason": "source_locked"}}),
        ("start_owner_follow", (), {"ok": False, "error": "camera_disabled"}),
        ("read_text_ocr", (), {"ok": False, "error": "no_frame_available"}),
    ],
)
def test_the_camera_module_refused(tool, args, refusal) -> None:
    said = getattr(Robot(camera=refusal), tool)(*args)
    assert (refusal.get("error") or refusal["head"]["reason"]) in said
    assert not tool_result_succeeded(tool, said)


@pytest.mark.parametrize("board", [None, {"ok": False, "err": "buzzer_disabled"}])
@pytest.mark.parametrize(("tool", "args"), [("play_sound", ("bb8",)), ("print_to_lcd", ("Merhaba", "Ali"))])
def test_the_board_did_not_do_it(tool, args, board) -> None:
    assert not tool_result_succeeded(tool, getattr(Robot(board=board), tool)(*args))


def test_what_was_done_is_told_as_done() -> None:
    robot = Robot(camera={"ok": True, "relationship": "family", "recognition_level": 4}, board={"ok": True})
    assert robot.remember_person("Ayşe", "family") == "Remembered the name Ayşe (family)."
    assert robot.asked[-1]["face"] is False
    assert tool_result_succeeded("remember_person", robot.remember_person("Ayşe"))
    assert tool_result_succeeded("focus_person", robot.focus_person("Ayşe"))
    assert tool_result_succeeded("play_sound", robot.play_sound("bb8"))
    assert tool_result_succeeded("start_owner_follow", robot.start_owner_follow())


def test_somebody_who_is_introduced_is_saved_with_their_face() -> None:
    robot = Robot(camera={"ok": True, "relationship": "friend", "face": {"ok": True, "samples": 4}})
    robot.heard = "bu arkadaşım Ayşe"
    assert "recognise Ayşe" in robot.remember_person("Ayşe", "friend") and robot.asked[-1]["face"] is True
    robot = Robot(camera={"ok": True, "relationship": "known", "face": {"ok": False, "message": "Yüz görünmüyor."}})
    assert "Ask for it" in robot.register_face("Ayşe") and not robot.asked  # nobody has said this name: a guess
    robot.heard = "yüzümü kaydet, adım Ayşe"
    said = robot.register_face("Ayşe")
    assert "NOT the face" in said and "Yüz görünmüyor." in said and tool_result_succeeded("register_face", said)
    robot.heard, robot.heard_before = "Ayşe", "beni hatırla"
    robot.remember_person("Ayşe")
    assert robot.asked[-1]["face"] is True
    robot.heard, robot.world_state = "beni hatırla", SimpleNamespace(get_state=lambda: {"speaker": "Emir"})
    assert "Ask for it" in robot.remember_person("Can") and robot.remember_person("Emir").startswith("Only the name")


@pytest.mark.parametrize("name", ["", "user", "Ben", "kullanıcı"])
def test_without_a_name_nobody_is_saved(name) -> None:
    robot = Robot(camera={"ok": True})
    said = robot.remember_person(name)
    assert "Ask for it" in said and not robot.asked and not tool_result_succeeded("remember_person", said)


@pytest.mark.parametrize(("name", "sentence"), [
    ("Ayşe", "Bak, bu Ayşe."), ("Ayşe", "bu benim en iyi arkadaşım Ayşe"), ("Ayşe Yılmaz", "Bu Ayşe Yılmaz"),
    ("Ayşe", "Ben Ayşe'yim"), ("Emir", "ben emir"), ("Işıl", "ben de Işıl"), ("Ayşe", "Benim adım Ayşe"),
    ("Emir", "beni hatırla"), ("Emir", "yüzümü kaydet"), ("Ayşe", "Sana Ayşe'yi tanıştırayım"),
    ("Alice", "This is my friend Alice"), ("Alice", "I'm Alice"), ("Alice", "my name is Alice"),
])
def test_they_stand_in_front(name, sentence) -> None:
    assert is_in_front(name, sentence)


@pytest.mark.parametrize(("name", "sentence"), [
    ("Zeynep", "Kız kardeşimin adı Zeynep"), ("Zeynep", "Bu akşam Zeynep gelecek"), ("Ali", "Bu akşam arkadaşım Ali gelecek"),
    ("Zeynep", "Ben Zeynep'i çok seviyorum"), ("Zeynep", "Bu konuda Zeynep haklı"), ("Ahmet", "Ahmet benim kardeşim"),
    ("Ali", "bu Ali'nin arabası"), ("Ali", "Ben Ali'yle konuştum"), ("Bob", "My brother is called Bob"), ("Zeynep", "Zeynep"),
    ("Ayşe", ""),
])
def test_they_are_only_talked_about(name, sentence) -> None:
    assert not is_in_front(name, sentence, before="annemin adı ne")


@pytest.mark.parametrize(("sentence", "asks"), [
    ("ben kimim", True), ("Beni tanıyor musun?", True), ("adımı biliyor musun", True), ("Who am I?", True),
    ("do you still remember me", True), ("sen kimsin", False), ("beni hatırla", False), ("Atatürk kimdir", False),
])
def test_they_ask_who_they_are(sentence, asks) -> None:
    assert asks_who_they_are(sentence) is asks


def test_the_robot_never_guesses_who_asks() -> None:
    assert "this is Emir" in who_is_asking("Emir", ["Ayşe", "Unknown"]) and "this is Ayşe" in who_is_asking("", ["Ayşe"])
    assert "do not know this face" in who_is_asking("", ["Unknown"]) and "do not see them" in who_is_asking("Unknown", [])
    assert "never guess" in who_is_asking("", ["Ayşe", "Emir"])  # which of the two it is, is not known


def test_the_tool_is_offered_when_somebody_is_introduced() -> None:
    assert all(map(may_introduce_somebody, ["bu Ayşe", "beni hatırla", "ben Can", "this is my friend Bob"]))
    assert may_introduce_somebody("Can", "yüzümü kaydet") and not may_introduce_somebody("Can", "saat kaç")
    assert not may_introduce_somebody("boş ver", "yüzümü kaydet")
    assert not any(map(may_introduce_somebody, ["ışıkları aç", "bugün hava nasıl olacak", "saat kaç"]))


def test_a_name_that_the_model_put_under_another_word_is_understood() -> None:
    tools, read = ToolRegistry.__new__(ToolRegistry), ToolRegistry._validate_and_filter_args
    schema = next(one for one in get_all_tool_definitions() if one["function"]["name"] == "remember_person")
    for word in ("subject", "person", "person_name"):
        assert read(tools, "remember_person", None, schema, {word: "Ayşe"}) == {"name": "Ayşe"}
    assert read(tools, "remember_person", None, schema, {"name": "Can", "subject": "Ayşe"}) == {"name": "Can"}
    with pytest.raises(ValueError, match="missing required argument 'name'"):
        read(tools, "remember_person", None, schema, {"fact": "çay sever"})


@pytest.mark.parametrize(("asked", "answer", "result", "is_true"), [
    ("sola bak", "Sola bakıyorum Emir.", "The head did not move: failed, source_locked", False),
    ("Sağa bakar mısın?", "Tamam, sağa baktım.", None, False),
    ("look up", "I'm looking up now.", None, False),
    ("sola bak", "Sola bakıyorum Emir.", "Head moved to pan=35, tilt=90.", True),
    ("nereye bakıyorsun", "Sola bakıyorum.", None, True),  # it tells where it looks, nobody asked for a move
    ("sola bak", "Başımı çeviremedim.", "The head did not move: failed, move_error", True),
])
def test_it_does_not_say_that_it_looks_there_when_the_head_did_not_move(asked, answer, result, is_true) -> None:
    from modules.agent_core.services.empty_promises import empty_promise

    used = [{"tool": "move_head", "result": result}] if result else []
    assert (empty_promise(answer, used, asked) == "") is is_true
