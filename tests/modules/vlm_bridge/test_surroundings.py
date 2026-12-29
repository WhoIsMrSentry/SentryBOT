""""What is in my hand?", "what is on my right?": a list is made from a sharp picture, and the answer from the list.

Measured on 2026-12-29 with drawn rooms: asked for the answer itself the camera model was right 2 to 3 times out of 9,
through the list it was right 7 to 8 times.
"""
from __future__ import annotations

import json
import time

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from modules.vlm_bridge.config_loader import load_config  # noqa: E402
from modules.vlm_bridge.services.camera_shot import cells_of_people, changed_cells, thumbnail  # noqa: E402
from modules.vlm_bridge.services.surroundings import Surroundings  # noqa: E402
from modules.vlm_bridge.services.things_text import asked_side, things_text  # noqa: E402
from modules.vlm_bridge.services.vision_client import VisionClient  # noqa: E402

EMIR = {"label": "person", "name": "Emir", "confidence": 0.9}
ROOM = {
    "held": "fincan, kahverengi", "person": "gri tişört", "detail": "",
    "things": [
        {"name": "lamba", "side": "left", "where": "komodinin üstünde"},
        {"name": "tablo", "side": "middle", "where": "duvarda"},
        {"name": "kitap", "side": "right", "where": "rafta"},
    ],
}


class Model(VisionClient):
    def __init__(self, said):
        super().__init__()
        self.said, self.widths = said, []

    def _call_model(self, _prompt, picture, _tokens, _turn):
        self.widths.append(len(picture))
        return self.said


class Camera:
    def __init__(self, said=ROOM, people=(EMIR,), frame=128):
        self.vlm_client = Model(json.dumps(said) if isinstance(said, dict) else said)
        self.people = list(people)
        self.frame = None if frame is None else np.full((720, 1280, 3), frame, np.uint8)

    def is_local_camera_available(self):
        return True

    def _grab_frame(self):
        return self.frame

    def people_in(self, _frame):
        return self.people


def _look(question="Etrafta ne var?", **camera):
    return Surroundings(None, Camera(**camera)).look(question)


def test_the_answer_names_what_is_there_and_who():
    seen = _look()
    assert seen["ok"] and "Emir" in seen["answer"]
    for thing in ("fincan", "gri tişört", "lamba (komodinin üstünde)", "tablo", "kitap"):
        assert thing in seen["text"]


@pytest.mark.parametrize(("camera", "reason", "words"), [
    ({"frame": None}, "no_picture", "Kamera kapalı"),
    ({"frame": 3}, "dark", "karanlık"),
    ({"said": ""}, "no_answer", "cevap vermiyor"),
])
def test_it_says_why_it_sees_nothing(camera, reason, words):
    seen = _look(**camera)
    assert not seen["ok"] and seen["reason"] == reason and words in seen["text"]


def test_what_was_seen_is_known_for_a_while():
    eyes = Surroundings({"remembers_s": 60}, Camera())
    assert eyes.known()[0] == []
    eyes.look("Bu ne?")
    names, ago_s = eyes.known()
    assert names == ["lamba", "tablo", "kitap", "fincan, kahverengi"] and ago_s < 5
    eyes.saw(["anahtar"], time.time() - 30)  # the look round for lost things tells it too
    assert eyes.known()[0] == ["anahtar"]
    eyes.saw(["anahtar"], time.time() - 90)
    assert eyes.known()[0] == []


@pytest.mark.parametrize(("question", "there", "not_there"), [
    ("Sağımda ne var?", "Soran kişinin sağında: lamba", "kitap"),  # they face the camera
    ("Peki sol tarafımda?", "Soran kişinin solunda: kitap", "lamba"),
    ("SAĞIMDA NE VAR", "Soran kişinin sağında: lamba", "kitap"),
    ("What is on my left?", "Soran kişinin solunda: kitap", "lamba"),
    ("Senin sağında ne var?", "Sağında: kitap", "lamba"),  # the robot's own right
    ("Bu ne?", "şunu gösteriyor: fincan", "lamba"),
    ("Elimdeki ne?", "şunu gösteriyor: fincan", "lamba"),
    ("Arkamda ne var?", "arkasında ve çevresinde: lamba", "fincan"),
    ("Arkanda ne var?", "arkan görünmüyor", "lamba"),
])
def test_only_what_was_asked_about_is_told(question, there, not_there):
    text = things_text(ROOM, [EMIR], question)
    assert there in text and not_there not in text


@pytest.mark.parametrize("question", ["Masanın sağında ne var?", "Sağda ne var?", "Şu anda ekranda ne var?", "Bu odada ne var?"])
def test_other_questions_get_the_whole_list(question):
    assert asked_side(question, True) == ("", "") and "Soran kişinin solunda: kitap" in things_text(ROOM, [EMIR], question)


def test_an_empty_hand_and_an_empty_side_are_told():
    empty = {**ROOM, "held": "", "things": []}
    assert "elinde bir şey görünmüyor" in things_text(empty, [EMIR], "Bu ne?")
    assert "bir eşya seçilemiyor" in things_text(empty, [EMIR], "Sağımda ne var?")


def test_without_a_person_the_sides_are_those_of_the_robot():
    text = things_text({**ROOM, "held": "", "person": ""}, [], "Ne görüyorsun?")
    assert "Solunda: lamba" in text and "Sağında: kitap" in text and "Soran" not in text


def test_a_stranger_is_not_given_a_name():
    text = things_text(ROOM, [{"label": "person", "name": "Unknown"}], "Kameradaki kim?")
    assert "adını bilmiyorsun" in text and "Unknown" not in text


def test_the_model_may_leave_words_out_or_repeat_itself():
    line = {"name": "Kitap", "side": "shelf", "where": None}
    answer = Model(json.dumps({"held": "yok", "things": [line, line, "kitap", {}, {"name": ""}]})).list_things(
        np.zeros((48, 64, 3), np.uint8), 'Bu "ne"?'
    )
    assert answer["held"] == "" and [thing["name"] for thing in answer["things"]] == ["Kitap"]
    assert Model('{"summary": "bir oda"}').list_things(np.zeros((48, 64, 3), np.uint8), "Bu ne?") is None


def test_only_for_a_person_the_picture_is_large():
    camera = Camera()
    camera.frame = np.random.default_rng(1).integers(0, 255, (720, 1280, 3), np.uint8)
    camera.vlm_client.analyze_frame(camera.frame)
    Surroundings(None, camera).look("Bu ne?")
    small, large = camera.vlm_client.widths
    assert large > 2 * small


def test_two_pictures_are_compared_without_the_people():
    before, after = np.full((720, 1280, 3), 120, np.uint8), np.full((720, 1280, 3), 120, np.uint8)
    after[300:420, 600:720] = 10
    one, other = thumbnail(before), thumbnail(after)
    assert changed_cells(one, one) == 0 and changed_cells(one, other) >= 3
    assert changed_cells(one, other, without=cells_of_people([(600, 300, 720, 420)], before)) == 0


def test_the_shipped_settings_are_known():
    shipped = load_config()["vision"]["surroundings"]
    assert set(shipped) == set(Surroundings(None, None).cfg)


def test_somebody_who_looks_down_is_not_nobody():
    """Seen with the user's webcam on 2026-12-29: no face was found, and the robot said that nobody was there."""
    camera = Camera(people=())
    eyes = Surroundings({"somebody_lasts_s": 45}, camera)
    seen = eyes.look("Kameradaki kim?")
    assert "yüzü görünmüyor" in seen["text"] and "kimse görünmüyor" not in seen["answer"]
    assert eyes.faceless_ago_s() < 5
    eyes.saw_somebody(True, time.time() - 60)
    assert eyes.faceless_ago_s() is None
    camera.people = [EMIR]
    assert "Emir" in eyes.look("Kameradaki kim?")["text"] and eyes.faceless_ago_s() is None


def test_an_empty_room_is_empty():
    eyes = Surroundings(None, Camera(said={**ROOM, "held": "", "person": ""}, people=()))
    assert "kimse görünmüyor" in eyes.look("Ne görüyorsun?")["answer"] and eyes.faceless_ago_s() is None


@pytest.mark.parametrize(("said", "told"), [
    ("Tek bir genç erkek oturuyor", "Tek bir genç kişi oturuyor"), ("Kadının elinde fincan var", "kişinin elinde fincan var"),
    ("Adamın yanında kızıl bir perde", "kişinin yanında kızıl bir perde"), ("Kızgın görünüyor", "Kızgın görünüyor"),
])
def test_a_guess_about_somebodys_gender_is_not_told(said, told):
    from modules.vlm_bridge.services.vision_client import without_gender

    assert without_gender(said) == told
