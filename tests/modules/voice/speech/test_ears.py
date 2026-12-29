"""Before "Hey Mycroft" nothing counts but the stop word; after it exactly one sentence does."""
from __future__ import annotations

from concurrent.futures import Future
import time
from types import SimpleNamespace
from typing import Any, List

import numpy as np
import pytest

from modules.voice.audio_router import SoundChunk
from modules.voice.speech.services.ears import Ears
from modules.voice.speech.services.local_stt import LocalText
from modules.voice.speech.services.recognizer import RecognitionResult, Recognizer
from modules.voice.speech.services.wake_phrase import after_the_wakeword, strip_wakeword_prefix, without_the_wakeword
from modules.voice.speech.xSpeechService import SpeechService


def _wait(condition: Any, seconds: float = 2.0) -> bool:
    until = time.time() + seconds
    while not condition() and time.time() < until:
        time.sleep(0.01)
    return bool(condition())


@pytest.fixture
def told() -> List[tuple]:
    return []


@pytest.fixture
def ears(told, monkeypatch) -> Any:
    ears = Ears(needs_wakeword=True)
    ears.window_s = 0.15
    ears.on_change(lambda called, understood: told.append((called, understood)))
    yield ears
    ears.understood()


def test_the_wake_word_opens_the_ears_for_one_sentence(ears, told):
    assert not ears.open
    ears.call()
    assert ears.open
    ears.understood()
    assert not ears.open and told == [(True, False), (False, True)]


def test_the_ears_close_when_nobody_says_anything(ears, told):
    ears.call()
    assert _wait(lambda: told == [(True, False), (False, False)]) and not ears.open


def test_who_began_to_talk_in_time_may_finish(ears, told):
    ears.call()
    ears.voice(True)
    time.sleep(0.3)
    assert ears.open
    ears.voice(False)  # it was only a noise, and the time is up
    assert not ears.open and told[-1] == (False, False)


def test_a_sentence_without_end_does_not_keep_the_ears_open(ears, monkeypatch):
    monkeypatch.setattr("modules.voice.speech.services.ears._LONGEST_SENTENCE_S", 0.1)
    ears.call()
    ears.voice(True)
    assert _wait(lambda: not ears.open, 1.0)


def test_a_second_wake_word_starts_the_time_anew(ears, told):
    ears.call()
    time.sleep(0.1)
    ears.call()
    time.sleep(0.1)
    assert ears.open and told == [(True, False), (True, False)]


def test_an_old_time_limit_does_not_end_a_new_call(ears, told):
    ears.call()
    old = ears._timer
    ears.call()
    old.function()  # it ran out just when the wake word came again
    assert ears.open


def test_a_listener_that_fails_does_not_stop_the_others(told):
    ears = Ears(needs_wakeword=True)
    ears.on_change(lambda *_: 1 / 0)
    ears.on_change(lambda called, _u: told.append(called))
    ears.call()
    ears.understood()
    assert told == [True, False]


@pytest.mark.parametrize(
    "heard, command",
    [
        ("hey microft", ""),
        ("peymacroft", ""),
        ("hey micro", ""),
        ("hey mincroft dört artı beş", "dört artı beş"),
        ("hem microft ışıkları kapat", "ışıkları kapat"),
        ("mikroft saat kaç", "saat kaç"),
        ("mikrofonu kapat", None),
        ("minecraft oynayalım mı", None),
        ("hey mehmet gel", None),
        ("micro sd kart", None),
        ("", None),
    ],
)
def test_the_wake_word_is_known_by_its_sound(heard, command):
    assert after_the_wakeword(heard) == command


def test_a_name_stays_where_it_chooses_the_persona():
    assert strip_wakeword_prefix("Sentry moduna geç") == "Sentry moduna geç"
    assert strip_wakeword_prefix("Sentry'ye dön") == "Sentry'ye dön"
    assert strip_wakeword_prefix("Sentry, nasılsın") == "nasılsın"
    assert without_the_wakeword("Hey Minecraft Sentry moduna geç") == "Sentry moduna geç"


@pytest.fixture
def recognizer(monkeypatch) -> Any:
    state = SimpleNamespace(addressed=False, calls=0, online=[])

    def called() -> None:
        state.calls, state.addressed = state.calls + 1, True

    rec = Recognizer({"language": "tr"}, is_addressed=lambda: state.addressed, on_called=called)
    monkeypatch.setattr(rec, "recognize_pcm", lambda pcm, **_k: state.online.append(pcm) or ("Hey Minecraft hava nasıl", "tr"))
    state.says = lambda text: rec._understand(b"\x01\x00" * 800, _heard(text))
    return state


def _heard(text: str) -> "Future[LocalText]":
    future: "Future[LocalText]" = Future()
    future.set_result(LocalText(text, -0.6))
    return future


def test_what_is_said_in_the_room_stays_on_the_robot(recognizer):
    assert recognizer.says("yarın sınavım var çok heyecanlıyım")[0] == ""
    assert recognizer.online == [] and recognizer.calls == 0


def test_the_stop_word_needs_no_wake_word(recognizer):
    assert recognizer.says("dur")[0] == "dur"
    assert recognizer.online == [] and recognizer.calls == 0


@pytest.mark.parametrize("written", ["robottur", "hemen dur", "emen dur"])
def test_the_stop_word_is_known_however_it_is_written(recognizer, written):
    assert recognizer.says(written)[0] == "dur"


def test_a_missed_wake_word_is_found_in_the_text(recognizer):
    assert recognizer.says("hey microft")[0] == ""
    assert recognizer.calls == 1 and recognizer.online == []


def test_a_command_after_a_missed_wake_word_is_read_without_it(recognizer):
    assert recognizer.says("hey microft hava nasıl")[0] == "hava nasıl"
    assert recognizer.calls == 1 and len(recognizer.online) == 1


@pytest.fixture
def service() -> Any:
    service = SpeechService()
    service.answered, service.stopped = [], []
    service.set_default_callback(lambda result: service.answered.append(result.text) if result.is_final else None)
    service.on_stop_word = service.stopped.append
    yield service
    service.ears.understood()
    service.stop()


def _say(service: Any, *texts: str) -> None:
    results = [RecognitionResult(text, True, 0.9, "tr") for text in texts]
    service.recognizer = SimpleNamespace(
        run=lambda _stream: iter(results), status=lambda: {"ok": True, "language": "tr"}, request_reset=lambda **_k: None
    )
    service._audio_router = SimpleNamespace(get_capture=lambda: SimpleNamespace(stream=lambda stop_event: iter(())))
    service.start()


def test_only_the_sentence_after_the_wake_word_is_answered(service):
    assert service.ears.needs_wakeword, "the robot must not listen before its wake word"
    _say(service, "bugün hava nasıl")
    assert service.answered == [] and service.stt_status()["waiting_for_wakeword"]
    service.on_wakeword_triggered("hey_mycroft_v0.1")
    _say(service, "bugün hava nasıl", "akşama ne yesek")
    assert service.answered == ["bugün hava nasıl"]


def test_the_wake_word_itself_is_no_sentence(service):
    service.on_wakeword_triggered("hey_mycroft_v0.1")
    _say(service, "Hey Minecraft", "saat kaç")
    assert service.answered == ["saat kaç"]


def test_the_stop_word_is_obeyed_but_not_answered(service):
    _say(service, "dur")
    assert service.stopped == ["dur"] and service.answered == []


def test_nothing_makes_the_robot_deaf_once_it_was_called(service):
    service.set_stt_suppressed(True)
    service.on_wakeword_triggered("hey_mycroft_v0.1")
    service.set_stt_suppressed(True)  # an old answer that is still on its way
    assert not service.is_stt_suppressed()
    _say(service, "saat kaç")
    assert service.answered == ["saat kaç"]


def test_nobody_sees_the_robot_listen_before_it_was_called(service):
    shown: List[bool] = []
    service.set_voice_listener(shown.append)
    service._on_turn_cue({"suggested_cue": "speech_started"})
    service._show_partial(RecognitionResult("bugün hava", False))
    assert shown == [] and service.answered == []
    service.on_wakeword_triggered()
    service._on_turn_cue({"suggested_cue": "speech_started"})
    assert shown == [True]


def test_the_first_words_after_an_interruption_are_not_taken_for_the_robot(service):
    voice = np.full(480, 1500, dtype="<i2").tobytes()
    service._stt_input_gain, service._auto_language = 1.0, False
    service.set_tts_playback_state(True, estimated_rms=1400.0)
    service.set_tts_playback_state(False)  # it was silenced just now; its echo is still reckoned with
    assert service._condition_mono_chunk(voice, 1500.0) != voice
    service.on_wakeword_triggered("hey_mycroft_v0.1")
    assert service._condition_mono_chunk(voice, 1500.0) == voice


def test_words_said_before_the_wake_word_was_found_are_kept(service):
    """The robot talks, somebody says "Hey Mycroft Sentry moduna geç", and it is found at the last word."""
    resets: List[float] = []
    service.recognizer = SimpleNamespace(request_reset=lambda drop_sec, called_ago_s: resets.append(drop_sec), cfg=SimpleNamespace(samplerate=16000))
    service._stt_input_gain, service._auto_language, service._direction = 1.0, False, None
    service._echo_canceller = None
    service._get_capture_channels = lambda: 1
    service.set_tts_playback_state(True, estimated_rms=3000.0)
    spoken = [np.full(480, 1000 + i, dtype="<i2").tobytes() for i in range(6)]

    def microphone():
        for i, sound in enumerate(spoken):
            if i == 4:
                service.on_wakeword_triggered("hey_mycroft_v0.1", heard_at=101.0)  # sound 1 was its last
            yield SoundChunk.at(sound, 100.0 + i)

    given = list(service._direction_wrapper(microphone()))
    assert resets == [0.0]
    assert given[:4] != spoken[:4], "while the robot talks a quiet voice is held down"
    assert given[4:] == [*spoken[2:5], spoken[5]]


def test_the_detector_gets_whole_frames_whatever_the_microphone_sends():
    from modules.voice.wakeword.services.openwakeword_runner import FRAME, OpenWakewordRunner

    runner = object.__new__(OpenWakewordRunner)
    runner._input_channels = 2
    sound = np.arange(2 * 4096, dtype="<i2").tobytes()
    frames = list(runner._whole_frames(sound[i : i + 4096] for i in range(0, len(sound), 4096)))
    assert [len(frame) for frame in frames] == [FRAME * 4] * 3
    assert b"".join(frames) == sound[: 3 * FRAME * 4]
