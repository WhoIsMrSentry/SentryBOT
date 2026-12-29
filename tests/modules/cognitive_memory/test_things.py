"""Where things were seen last: found again by any form of the name, the newest place wins."""
from __future__ import annotations

import sqlite3

import pytest

from modules.cognitive_memory.db import SocialDB
from modules.cognitive_memory.services.text_utils import same_thing, shared_words


@pytest.fixture
def db(tmp_path):
    store = SocialDB(tmp_path / "social.sqlite3")
    yield store
    store.close()


@pytest.mark.parametrize(("wanted", "name"), [
    ("anahtar", "siyah anahtar"), ("anahtarım", "anahtar"), ("gözlüğüm", "gözlük"), ("Kitabım", "kitap"),
    ("bardağı", "bardak"), ("cep telefonu", "telefon"), ("kumanda", "televizyon kumandası"), ("GÖZLÜK", "güneş gözlüğü"),
])
def test_one_thing_has_many_forms(wanted, name):
    assert same_thing(wanted, name)


@pytest.mark.parametrize(("wanted", "name"), [
    ("telefon", "televizyon"), ("anahtar", "anahtar kutusu"), ("kitap", "kitaplık rafı"), ("çay", "çaydanlık"), ("", "kitap"),
])
def test_another_thing_is_not_taken_for_it(wanted, name):
    assert not same_thing(wanted, name)


def test_the_newest_place_wins(db):
    db.things.saw("Anahtar", place="masanın üstünde", near=["bardak"], pan=120, tilt=95, seen_at=1000)
    db.things.saw("anahtar", place="rafta", pan=60, tilt=80, seen_at=2000)
    [found] = db.things.find("anahtarım")
    assert (found["name"], found["place"], found["pan"], found["seen_at"]) == ("anahtar", "rafta", 60, 2000)
    assert found["near"] == [] and found["times"] == 2


def test_an_old_picture_does_not_replace_a_newer_place(db):
    db.things.saw("anahtar", place="rafta", seen_at=2000)
    db.things.saw("anahtar", place="masada", seen_at=1000)
    assert db.things.find("anahtar")[0]["place"] == "rafta"


def test_more_fitting_words_come_first(db):
    db.things.saw("araba anahtarı", place="askıda", seen_at=1000)
    db.things.saw("ev anahtarı", place="masada", seen_at=2000)
    assert [t["name"] for t in db.things.find("araba anahtarım")] == ["araba anahtarı", "ev anahtarı"]
    assert [t["name"] for t in db.things.find("anahtar")] == ["ev anahtarı", "araba anahtarı"]
    assert db.things.find("gözlük") == []


def test_things_survive_a_restart_and_an_old_file_gets_the_table(tmp_path):
    path = tmp_path / "social.sqlite3"
    SocialDB(path).close()
    with sqlite3.connect(path) as con:
        con.execute("DROP TABLE things")
    con.close()
    first = SocialDB(path)
    first.things.saw("gözlük", place="koltukta", seen_at=1000)
    first.close()
    second = SocialDB(path)
    assert second.things.find("gözlüğüm")[0]["place"] == "koltukta"
    assert second.things.prune_older_than(days=90) == 1
    second.close()


def test_a_note_in_a_full_sentence_is_found_by_one_word():
    assert shared_words("mantı", "Kullanıcının en sevdiği yemek mantıdır") and shared_words("çay", "içtiği şey çaydır")
    assert not shared_words("mantı", "Kullanıcı mantar sevmez")
