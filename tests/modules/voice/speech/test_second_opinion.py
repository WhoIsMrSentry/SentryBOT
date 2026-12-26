"""The owner said "GitHub hesabına bak"; the robot heard "the top hits on the back" and answered in English."""
from __future__ import annotations

import time
from concurrent.futures import Future

import pytest

from modules.voice.speech.services import online_stt
from modules.voice.speech.services.local_stt import LocalConfig, LocalText
from modules.voice.speech.services.recognizer import Recognizer
from modules.voice.speech.services.second_opinion import SecondOpinion

SOUND = b"\x01\x00" * 4000
NAMES = [{"written": ["kitap", "gitar"], "meant": "GitHub", "before": ["hesab", "io"]}]

# Measured with spoken sentences: Turkish service, English service, model on the robot and how sure it was.
HEARD = [
    ("kitap hesabına bak", "the top hits on the back", "gitav hesabına bak", -0.65, "tr"),
    ("top sahada", "talk louder", "top sahada", -0.23, "tr"),
    ("sol tarafa dön", "Solitaire for done", "sol tarafa dön", -0.47, "tr"),
    ("sarı Time Furkan manat", "set a timer for 10 minutes", "sadece tanrı kötel menet", -1.05, "en"),
    ("çalıyor Face", "show me your face", "çamlı yo fes", -1.17, "en"),
    ("See you later", "see you later", "sinyolayacağım", -0.96, "en"),
    ("varken YouTube", "what can you do", "varken yoğu", -0.65, "en"),
]


@pytest.fixture()
def service(monkeypatch):
    """Both languages of the online service; `late` is how long the English text takes."""

    def answers(turkish: str, english: str, late: float = 0.0) -> None:
        def text(_audio, tag):
            time.sleep(late if tag.startswith("en") else 0.0)
            return (turkish if tag.startswith("tr") else english), tag

        monkeypatch.setattr(online_stt, "transcribe_single_language", text)

    pytest.importorskip("speech_recognition")
    return answers


@pytest.mark.parametrize("turkish, english, own, sure, language", HEARD, ids=[row[1] for row in HEARD])
def test_the_robots_own_ear_settles_the_language(service, turkish, english, own, sure, language):
    service(turkish, english)
    opinion = SecondOpinion(lambda: LocalText(own, sure), LocalConfig())
    text, spoken = online_stt.transcribe_google_multilang(SOUND, opinion=opinion)
    assert (text, spoken) == (turkish if language == "tr" else english, language)


def test_nobody_waits_for_english_once_it_is_turkish(service):
    service("top sahada", "talk louder", late=1.0)
    began = time.monotonic()
    opinion = SecondOpinion(lambda: LocalText("top sahada", -0.23), LocalConfig())
    assert online_stt.transcribe_google_multilang(SOUND, opinion=opinion)[1] == "tr"
    assert time.monotonic() - began < 0.3


def test_without_a_local_text_nothing_changes(service):
    service("Please Andreas yourself", "please introduce yourself")
    opinion = SecondOpinion(LocalText, LocalConfig())
    assert online_stt.transcribe_google_multilang(SOUND, opinion=opinion) == ("please introduce yourself", "en")


def test_the_sentence_from_the_log_arrives_as_it_was_said(service):
    service("kitap hesabına bak", "the top hits on the back")
    ears = Recognizer({"language": "tr", "misheard_beside": NAMES})
    heard: "Future[LocalText]" = Future()
    heard.set_result(LocalText("gitav hesabına bak", -0.65))
    text, language = ears._understand(SOUND, heard)
    assert (ears._names.restore(text), language) == ("GitHub hesabına bak", "tr")
