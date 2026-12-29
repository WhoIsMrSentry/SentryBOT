"""Others talk as loudly as the caller, so nothing falls silent: the sentence is over when no new word comes.

On 2026-12-28 the robot had "can you introduce yourself" after 3 s and went on listening for 14 s more.
"""
from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

import numpy as np
import pytest

from modules.voice.speech.services.caller import Caller
from modules.voice.speech.services.listening import Listening, ListeningConfig, Sentence
from modules.voice.speech.services.turn_taking import DynamicTurnTakingEngine

FRAME_S = 0.03
LOUD = 12000.0  # everybody in the room, the wake word too
Part = Tuple[str, float]  # what the caller says (None of it: only the others are heard), seconds


class Room:
    """Every word is written into the sound as a number, and the recogniser finds the ones that were said to the end."""

    def __init__(self, reads_for_s: float = 0.0, **settings: float) -> None:
        self.caller = Caller()
        self.sentences: List[Sentence] = []
        self.asked = 0
        self.drowned_after_s = 99.0  # with this much of the others in it the recogniser finds no word any more
        self._words: Dict[int, Tuple[str, int]] = {}
        self._reads_for_s = reads_for_s
        self.listening = Listening(
            ListeningConfig(**settings),
            DynamicTurnTakingEngine(min_speech_duration_s=0.02, end_of_turn_silence_s=0.3, max_turn_timeout_s=15.0),
            self._read,
            cue=lambda _cue: None,
            on_partial=lambda *_: None,
            caller=self.caller,
        )

    def _read(self, pcm: bytes, _heard: object) -> Tuple[str, str]:
        self.asked += 1
        due = self.listening.clock + self._reads_for_s  # the network takes its time, on the clock of the sound
        while self.listening.clock < due - 1e-6:
            time.sleep(0.0005)
        sound = np.frombuffer(pcm, dtype="<i2")
        said = [word for number, (word, size) in self._words.items() if (sound == number).sum() >= 0.8 * size]
        noise_s = (sound == 1).sum() / 16000
        return " ".join(said) if noise_s < self.drowned_after_s else "", "tr"

    def play(self, *parts: Part, busy: bool = True) -> Optional[float]:
        """Seconds until a sentence was complete, if one was."""
        played = 0.0
        for word, seconds in parts:
            frames = round(seconds / FRAME_S)
            voice = bool(word) or busy
            number = 100 + len(self._words) if word else int(voice)
            if word:
                self._words[number] = (word, frames * 480)
            for _ in range(frames):
                self.listening.hear(np.full(480, number, dtype="<i2").tobytes(), LOUD if voice else 20.0, voice, False)
                played += FRAME_S
                time.sleep(0.002)
                self.sentences += self.listening.sentences()
                if self.sentences:
                    return played
        return None

    def call(self, busy_before: bool = True) -> None:
        self.play(("", 6.0), busy=busy_before)
        self.play(("hey", 0.9))
        self.sentences.clear()
        self._words.clear()
        self.caller.call(0.0)
        self.listening.start_over(0.0)
        self.asked = 0


@pytest.fixture
def room():
    rooms: List[Room] = []

    def build(*args, **settings) -> Room:
        rooms.append(Room(*args, **settings))
        return rooms[0]

    yield build
    for one in rooms:
        one.listening.close()


def test_the_sentence_is_over_when_the_others_go_on_without_a_new_word(room):
    here = room(1.0)
    here.call()
    took = here.play(("kendini", 0.6), ("tanıt", 0.6), ("", 12.0))
    assert here.sentences[0].text == "kendini tanıt"
    assert took is not None and took <= 6.5, "it was 8 s and the time to read them"


def test_also_when_the_others_begin_only_after_the_sentence(room):
    here = room(1.0)
    here.call(busy_before=False)
    here.play(("can", 0.4), ("you", 0.4), ("introduce", 0.7), ("yourself", 0.7))
    assert here.caller.longest_s is None, "nobody else was heard before: the sentence could last 15 s"
    here.play(("", 0.36), busy=False)  # one breath, then the others
    took = here.play(("", 14.0))
    assert here.sentences[0].text == "can you introduce yourself"
    assert took is not None and took <= 4.5, "it was 14 s"


def test_it_does_not_cut_off_somebody_who_goes_on_talking(room):
    here = room(1.0)
    here.call()
    slowly = [(word, 0.9) for word in "yarın sabah saat dokuzda annemi aramayı hatırlat".split()]
    here.play(*slowly, ("", 9.0))
    assert here.sentences[0].text == "yarın sabah saat dokuzda annemi aramayı hatırlat"


def test_a_breath_filled_by_the_others_does_not_end_it(room):
    here = room(0.5)
    here.call()
    here.play(("bana", 0.5), ("bir", 0.4), ("masal", 0.6), ("", 0.9), ("anlat", 0.6), ("", 9.0))
    assert here.sentences[0].text == "bana bir masal anlat"


def test_somebody_who_thinks_aloud_in_a_quiet_room_is_let_finish(room):
    here = room(0.3)
    here.call(busy_before=False)
    here.play(("bana", 0.5), ("yarın", 0.5))
    here.play(("", 0.36), busy=False)
    here.play(("", 1.5), ("ilaç", 0.6), ("hatırlat", 0.7))  # "ııı": a voice, but no word
    here.play(("", 3.0), busy=False)
    assert here.sentences[0].text == "bana yarın ilaç hatırlat"


def test_words_that_lead_on_get_more_time(room):
    for pause_s, text in ((1.6, "yarın hava güzel olursa gidelim"), (6.0, "yarın hava güzel olursa")):
        here = Room(0.2)
        try:
            here.call()
            here.play(("yarın", 0.7), ("hava", 0.6), ("güzel", 0.7), ("olursa", 0.8), ("", pause_s), ("gidelim", 0.8), ("", 9.0))
            assert here.sentences[0].text == text
        finally:
            here.listening.close()


def test_the_stop_word_is_not_waited_for(room):
    here = room(0.3)
    here.call()
    here.play(("dur", 0.36))
    here.play(("", 0.36), busy=False)
    took = here.play(("", 9.0))
    assert here.sentences[0].text == "dur" and took is not None and took <= 0.6


def test_the_others_alone_are_not_looked_up(room):
    here = room()
    here.play(("yarın", 1.0), ("", 0.36), ("maç", 1.0), ("", 6.0))
    assert here.asked == 0, "nobody called the robot"


def test_in_a_quiet_room_it_is_not_asked_more_often(room):
    here = room(0.2)
    here.call(busy_before=False)
    here.play(*[(word, 0.6) for word in "lütfen salonun ışıklarını yarı yarıya kıs".split()])
    here.play(("", 3.0), busy=False)
    assert here.sentences[0].text.endswith("kıs") and here.asked == 1


@pytest.mark.parametrize("drowned_after_s", [0.5, 1.6])
def test_what_was_understood_is_not_lost_when_the_noise_drowns_it(room, drowned_after_s):
    here = room(0.3)
    here.drowned_after_s = drowned_after_s
    here.call()
    took = here.play(*[(word, 0.6) for word in "bana kısa bir masal anlat".split()], ("", 12.0))
    assert here.sentences and here.sentences[0].text == "bana kısa bir masal anlat"[: len(here.sentences[0].text)]
    assert took is not None and took <= 3.0 + 3.5


def test_nor_when_a_silence_ends_the_sentence_after_the_noise(room):
    here = room(0.1)
    here.drowned_after_s = 0.3
    here.call(busy_before=False)
    here.play(("ışıkları", 0.7), ("kapat", 0.6))
    here.play(("", 0.36), busy=False)
    here.play(("", 0.6))
    here.play(("", 3.0), busy=False)
    assert here.sentences[0].text == "ışıkları kapat"


def test_it_can_be_switched_off(room):
    here = room(same_words_s=0.0)
    here.call()
    took = here.play(("kendini", 0.6), ("tanıt", 0.6), ("", 12.0))
    assert took == pytest.approx(8.0, abs=0.3)
