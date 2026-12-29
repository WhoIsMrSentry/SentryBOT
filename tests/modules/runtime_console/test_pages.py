"""The pages Kamera and Hafıza of the web console: what they show, and that they invent nothing."""
from __future__ import annotations

import base64
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from modules.cognitive_memory.db import SocialDB
from modules.runtime_console.api.router import get_router
from modules.runtime_console.services.pages import camera_page, face_page, memory_page
from modules.runtime_console.services.stage import Robot
from modules.visual_output.oled_faces.services.legacy_map import resolve_gesture

from .conftest import started_robot

SEEN = [
    {"label": "person", "name": "Deniz", "bbox": [96, 54, 480, 540], "confidence": 0.9, "distance_m": 1.4, "emotion": "joy"},
    {"label": "person", "name": "Unknown", "bbox": [500, 54, 700, 540], "confidence": 0.8},
    {"label": "cup", "bbox": [900, 500, 1000, 600], "confidence": 0.7},
]


@pytest.fixture
def seeing(robot):
    """The robot with a camera that sees, and its vision."""
    parts = started_robot(robot)
    vision = vars(parts["vlm_bridge"])
    vision.update(latest_results=SEEN, _last_frame_size=(960, 540), face_manager=SimpleNamespace(known_face_names=["Deniz"]))
    parts["camera"].status = lambda: {"running": True, "size": {"width": 960, "height": 540}}
    return parts


def test_what_the_camera_sees_is_marked_as_parts_of_the_picture(seeing):
    page = camera_page(Robot(seeing))
    known, stranger, cup = page["in_view"]
    assert known["box"] == [0.1, 0.1, 0.5, 1.0]
    assert (known["name"], known["person"], known["far_m"]) == ("Deniz", True, 1.4)
    assert (stranger["name"], stranger["far_m"]) == ("", None)
    assert (cup["label"], cup["person"]) == ("bardak", False)
    assert cup["box"][2:] == [1.0, 1.0]  # never outside the picture
    assert page["camera"]["sees"] and page["camera"]["runs"] and page["faces"] == ["Deniz"]


def test_without_a_size_of_the_picture_nothing_is_marked(seeing):
    seeing["vlm_bridge"]._last_frame_size = None
    assert camera_page(Robot(seeing))["in_view"] == []


def test_the_target_of_the_camera_chip(seeing):
    assert camera_page(Robot(seeing))["chip"] is None
    runner = SimpleNamespace(available=False, tracks=lambda: {"selection": {"label": "cat", "strategy": "largest"}})
    seeing["imx500_runner"] = runner
    assert camera_page(Robot(seeing))["chip"] is None  # the program is there, the camera is an ordinary one
    runner.available = True
    chip = camera_page(Robot(seeing))["chip"]
    assert (chip["name"], chip["strategy"]) == ("kedi", "largest") and ("person", "insan") in chip["known"]


def test_the_robots_own_display(seeing, tmp_path):
    from modules.visual_output.display.xDisplayService import DisplayService

    display = seeing["display"] = DisplayService({"enabled": True, "storage_dir": str(tmp_path)})
    screen = camera_page(Robot(seeing))["screen"]
    assert (screen["on"], screen["paints"], screen["current"], screen["gallery"]) == (True, False, None, [])
    display.show_image_bytes(b"\xff\xd8\xff picture", mime_type="image/jpeg", prompt="Turuncu bir kedi", source="test")
    screen = camera_page(Robot(seeing))["screen"]
    assert screen["current"]["prompt"] == "Turuncu bir kedi" and len(screen["gallery"]) == 1


@pytest.fixture
def remembers(robot, tmp_path):
    parts = started_robot(robot)
    db = parts["social_db"] = SocialDB(str(tmp_path / "social.sqlite3"))
    db.persons.upsert("Ece", relationship="friend", trust_score=0.4)
    owner = db.persons.upsert("Deniz", relationship="owner", is_owner=True, trust_score=0.9)
    db.moments.add_or_boost(owner["id"], "Kahvesini şekersiz içiyor.", 0.8)
    db.things.saw("anahtar", place="masada", near=["bardak"], seen_at=1000.0)
    vars(parts["autonomy"].brain).update(
        get_world_memory_recent=lambda _kind, _limit: {"items": [{"name": "Kahve", "summary": "Pazartesi tamir edildi.", "last_seen": 5.0}]},
        list_safe_places=lambda: {"places": [{"id": "quiet_corner", "name": "quiet_corner", "learned": False},
                                             {"id": "Masa", "name": "Masa", "learned": True}]},
        get_navigation_topomap=lambda: {"map": {"places": [{"id": "Masa", "name": "Masa", "motion_plan": [{"type": "drive"}]}]}},
    )
    return parts


def test_what_it_remembers(remembers):
    page = memory_page(Robot(remembers))
    owner, friend = page["people"]
    assert (owner["name"], owner["owner"], owner["trust"], owner["notes"]) == ("Deniz", True, 0.9, ["Kahvesini şekersiz içiyor."])
    assert (friend["name"], friend["owner"], friend["notes"]) == ("Ece", False, [])
    assert page["things"] == [{"name": "anahtar", "place": "masada", "near": ["bardak"], "at": 1000.0}]
    assert page["facts"][0]["text"] == "Pazartesi tamir edildi."


def test_a_place_is_listed_once_with_all_that_is_known_of_it(remembers):
    corner, table = memory_page(Robot(remembers))["places"]
    assert (corner["rest"], corner["route"], corner["learned"]) == (True, False, False)
    assert (table["rest"], table["route"], table["learned"]) == (True, True, True)


def test_the_built_in_map_is_not_taken_for_the_users_home(remembers, tmp_path):
    from modules.agent_core.services.slam import TopologicalMap

    home = tmp_path / "home.json"
    remembers["agent_core"].slam = TopologicalMap(str(home))
    rooms = memory_page(Robot(remembers))["rooms"]
    assert rooms["names"] and rooms["learned"] is False
    home.write_text("{}", encoding="utf-8")
    assert memory_page(Robot(remembers))["rooms"]["learned"] is True


def test_voice_and_ears(remembers):
    remembers["speech"].listening, remembers["speech"].track_status = True, lambda: {"tracking": True}
    voice = memory_page(Robot(remembers))["voice"]
    assert (voice["speaks"], voice["listens"], voice["turns"]) == (True, True, True)
    assert voice["wake"] is None  # this robot has no such module: the page says so and offers no switch


def test_an_empty_robot_invents_nothing():
    camera, memory = camera_page(Robot({})), memory_page(Robot({}))
    assert camera["camera"] == {"there": False, "sees": False, "runs": False, "size": None, "why": ""}
    assert (camera["in_view"], camera["chip"], camera["faces"], camera["screen"]["current"]) == ([], None, [], None)
    assert not any(memory[name] for name in ("people", "things", "facts", "places"))
    assert memory["rooms"] == {"names": [], "here": None, "learned": False}
    assert memory["voice"]["listens"] is None and memory["voice"]["here"]["name"] == ""


def test_the_faces_to_choose_from_come_with_their_pictures(robot):
    page = face_page(Robot(started_robot(robot)))
    faces = {face["name"]: face for face in page["faces"]}
    assert faces["happy"]["title"] == "mutlu" and len(base64.b64decode(faces["happy"]["picture"])) == 1024
    assert faces["happy"]["single"] and faces["happy"]["picture"] != faces["sad"]["picture"]
    assert page["lights"] is True and all(resolve_gesture(move["name"]).gesture == move["name"] for move in page["moves"])
    assert face_page(Robot({})) == {"lights": False, "faces": [], "moves": []}


def test_the_pages_are_served_and_protected(remembers, monkeypatch):
    app = FastAPI()
    app.include_router(get_router(remembers))
    client = TestClient(app)
    assert client.get("/runtime_console/page/kamera").json()["camera"]["there"] is True
    assert client.get("/runtime_console/page/hafiza").json()["people"][0]["name"] == "Deniz"
    assert client.get("/runtime_console/page/baska").status_code == 404
    monkeypatch.setenv("SENTRYBOT_RUNTIME_CONSOLE_TOKEN", "key-of-this-test")
    for path in ("page/hafiza", "moment/1"):
        assert client.get(f"/runtime_console/{path}").status_code == 401
        assert client.get(f"/runtime_console/{path}", params={"token": "key-of-this-test"}).status_code == 200
