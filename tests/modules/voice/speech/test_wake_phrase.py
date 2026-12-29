from __future__ import annotations

import pytest

from modules.voice.speech.services.wake_phrase import contains_wakeword, strip_wakewords, without_the_tail


def test_contains_wakeword() -> None:
    assert contains_wakeword("hey mycroft")
    assert contains_wakeword("hey sentrybot")
    assert contains_wakeword("Hey Sentry, what is up")
    assert not contains_wakeword("merhaba nasılsın")


def test_strip_wakewords() -> None:
    assert strip_wakewords("hey mycroft please help") == "please help"
    assert strip_wakewords("hey sentrybot please help") == "please help"
    assert strip_wakewords("hey sentrybot") == ""


@pytest.mark.parametrize("heard, command", [
    ("raft Sistemi kapat", "Sistemi kapat"), ("Croft, ışıkları yak", "ışıkları yak"), ("oft dur", "dur"), ("raft", ""),
    ("çift tekerlekli misin", "çift tekerlekli misin"), ("raftaki kitabı bul", "raftaki kitabı bul"), ("rafta ne var", "rafta ne var"),
])
def test_what_is_left_of_the_wake_word_is_no_part_of_the_command(heard, command) -> None:
    assert without_the_tail(heard) == command
