"""Hearing a name again never makes somebody less than they were."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.vlm_bridge.api.person import get_person_router
from modules.vlm_bridge.services.person_identity import PersonIdentityManager


LEARNED = {"Ayşe": {"ok": True, "samples": 5}, "Veli": {"ok": False, "reason": "no_face"}}


@pytest.fixture
def people(tmp_path):
    known = PersonIdentityManager(store_path=str(tmp_path / "people.json"), social_db=None)
    known._social_db = None
    return known


@pytest.fixture
def ask(people):
    app = FastAPI()
    camera = SimpleNamespace(person_identity=people, learn_face=lambda name: LEARNED[name])
    app.include_router(get_person_router(camera, "http://127.0.0.1:8080"))
    client = TestClient(app)
    return lambda **body: client.post("/person/remember", json=body).json()


def test_a_new_person_is_an_acquaintance(ask) -> None:
    assert (ask(name="Zeki")["relationship"], ask(name="Zeki")["recognition_level"]) == ("known", 2)
    assert ask(name="Veli", relationship="kuzen")["relationship"] == "known"


def test_the_relationship_brings_its_level(ask) -> None:
    assert ask(name="Ayşe", relationship="family")["recognition_level"] == 4


def test_a_name_heard_again_keeps_its_standing(ask, people) -> None:
    people.remember_person("Emir", relationship="owner", recognition_level=5)
    ask(name="Ayşe", relationship="family")

    assert ask(name="Ayşe")["relationship"] == "family"
    assert ask(name="Emir", relationship="friend")["relationship"] == "owner"
    assert people.get_person("Emir").owner_priority


def test_nobody_becomes_the_owner_by_the_word_alone(ask, people) -> None:
    assert ask(name="Veli", relationship="owner")["recognition_level"] < 5
    assert not people.get_person("Veli").owner_priority and people.get_person("Veli").relationship == "known"
    people.owner_is_called("Emir")
    assert ask(name="emir")["relationship"] == "owner"  # the settings say so


def test_a_name_is_saved_with_the_face_in_front(ask) -> None:
    assert "face" not in ask(name="Ayşe")
    assert ask(name="Ayşe", face=True)["face"]["message"] == "Ayşe artık yüzünden tanınıyor (5 örnek)."
    without = ask(name="Veli", face=True)
    assert without["ok"] and not without["face"]["ok"] and "yüz görünmüyor" in without["face"]["message"]


def test_somebody_can_still_be_set_lower_on_purpose(ask, people) -> None:
    ask(name="Ayşe", relationship="family")
    changed = people.update_relationship_by_name_or_id(name="Ayşe", relationship="known", recognition_level=2)
    assert (changed.relationship, changed.recognition_level) == ("known", 2)
