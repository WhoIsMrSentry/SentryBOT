"""A television keeps talking: the sentence after the wake word must end with the person, not with the programme."""
from __future__ import annotations

import time
from typing import Any, List, Optional, Tuple

import numpy as np
import pytest

from modules.voice.speech.services.caller import Caller, CallerConfig
from modules.voice.speech.services.listening import Listening, ListeningConfig, Sentence
from modules.voice.speech.services.turn_taking import DynamicTurnTakingEngine

FRAME_S = 0.03
TELEVISION, PERSON = 800.0, 2400.0
Part = Tuple[float, float]  # loudness, seconds


class Room:
    def __init__(self) -> None:
        self.caller = Caller()
        self.sentences: List[Sentence] = []
        self.cues: List[Any] = []
        self.listening = Listening(
            ListeningConfig(),
            DynamicTurnTakingEngine(min_speech_duration_s=0.02, end_of_turn_silence_s=0.3, max_turn_timeout_s=15.0),
            lambda pcm, _heard: ("lütfen kendini tanıt", "tr"),
            cue=lambda cue: self.cues.append(cue.get("suggested_cue")),
            on_partial=lambda *_: None,
            caller=self.caller,
        )

    def play(self, *parts: Part, own_voice: bool = False) -> Optional[float]:
        """Seconds until a sentence was complete, if one was."""
        played = 0.0
        for loudness, seconds in parts:
            for _ in range(round(seconds / FRAME_S)):
                pcm = np.full(480, int(loudness), dtype="<i2").tobytes()
                self.listening.hear(pcm, loudness, loudness > 100.0 and not own_voice, own_voice)
                played += FRAME_S
                time.sleep(0.001)
                self.sentences += self.listening.sentences()
                if self.sentences:
                    return played
        return None

    def call(self) -> None:
        self.caller.call(0.0)
        self.listening.start_over(0.0)


@pytest.fixture
def room():
    room = Room()
    yield room
    room.listening.close()


def _before_the_call(room: Room, television: float, wakeword: float = PERSON) -> None:
    room.play((television, 1.0), (television, 5.0))
    room.play((wakeword, 0.9))
    room.sentences.clear()
    room.call()


def test_the_sentence_ends_when_the_person_stops_although_the_television_goes_on(room):
    _before_the_call(room, TELEVISION)
    took = room.play((TELEVISION, 4.0), (PERSON, 1.5), (TELEVISION, 10.0))
    assert took is not None and took <= 4.0 + 1.5 + 1.3
    heard = np.frombuffer(room.sentences[0].pcm, dtype="<i2")
    assert (heard == int(PERSON)).sum() >= 1.4 * 16000  # all of it ...
    assert (heard == int(TELEVISION)).sum() <= 2.2 * 16000  # ... without most of what the television said before


def test_a_quiet_first_word_is_kept(room):
    _before_the_call(room, TELEVISION)
    room.play((1000.0, 0.45), (PERSON, 1.2), (TELEVISION, 5.0))  # "Bugün" is no louder than the television
    heard = np.frombuffer(room.sentences[0].pcm, dtype="<i2")
    assert (heard == 1000).sum() >= 0.4 * 16000


def test_a_quiet_word_in_the_sentence_does_not_end_it(room):
    _before_the_call(room, TELEVISION)
    took = room.play((PERSON, 0.9), (TELEVISION * 1.4, 1.2), (PERSON, 0.9), (TELEVISION, 10.0))
    assert took is not None and took > 3.0


def test_in_a_quiet_room_nothing_changes(room):
    _before_the_call(room, 20.0)
    assert room.caller.longest_s is None
    took = room.play((PERSON * 0.3, 1.5), (20.0, 5.0))
    assert took is not None and took <= 1.5 + 0.8


def test_somebody_as_loud_as_the_television_is_not_waited_for_for_ever(room):
    _before_the_call(room, TELEVISION, wakeword=TELEVISION)
    room.listening.cfg.same_words_s = 0.0  # the words are no help either
    took = room.play((TELEVISION, 20.0))
    assert took == pytest.approx(CallerConfig().longest_s, abs=0.3)


def test_the_television_alone_is_not_an_answer_to_the_wake_word(room):
    _before_the_call(room, TELEVISION)
    assert room.play((TELEVISION, 12.0)) is None
    assert "speech_dropped" in room.cues


def test_the_robots_own_voice_is_not_the_room(room):
    room.play((20.0, 5.0))
    room.play((3000.0, 9.0), own_voice=True)
    room.play((PERSON, 0.9))
    room.sentences.clear()
    room.call()
    assert room.caller.longest_s is None


def test_after_the_sentence_every_voice_counts_again(room):
    _before_the_call(room, TELEVISION)
    room.play((PERSON, 1.0), (TELEVISION, 5.0))
    room.caller.leave()
    assert room.caller.is_talking(TELEVISION, FRAME_S, True) and not room.caller.is_known


def test_settings_are_read_and_odd_ones_ignored():
    assert CallerConfig.read({"louder": "2", "colour": 1}).louder == 2.0
    assert CallerConfig.read(None) == CallerConfig()
