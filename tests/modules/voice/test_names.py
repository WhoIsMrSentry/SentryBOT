"""The robot's names: understood when a recogniser writes "century", and said right by both voices."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from modules.voice.speak.services.tts_piper_model import _pronounced
from modules.voice.speech.services.names import Names

SETTINGS = [
    (yaml.safe_load(Path(speech).read_text(encoding="utf-8")), yaml.safe_load(Path(speak).read_text(encoding="utf-8")))
    for speech, speak in (
        ("config/agent.yaml", "config/agent.yaml"),
        ("modules/voice/speech/config/config.yml", "modules/voice/speak/config/config.yml"),
    )
]
MISHEARD = [(speech.get("speech") or speech)["recognition"]["misheard_names"] for speech, _ in SETTINGS]


@pytest.mark.parametrize("misheard", MISHEARD)
@pytest.mark.parametrize(
    "written, meant",
    [
        ("Century nasılsın", "Sentry nasılsın"),
        ("switch century", "switch Sentry"),
        ("century'ye dön", "Sentry'ye dön"),
        ("bana biraz kendinden söz etsene sentri", "bana biraz kendinden söz etsene Sentry"),
        ("gla dos moduna geç", "GLaDOS moduna geç"),
        ("the 21st century", "the 21st century"),
        ("hangi century", "hangi century"),
        ("the painter lived one century ago in Rome", "the painter lived one century ago in Rome"),
        ("merkez nerede", "merkez nerede"),
    ],
)
def test_a_name_is_put_right_but_a_real_century_stays(misheard, written, meant):
    assert Names(misheard).restore(written) == meant


@pytest.mark.parametrize("nothing", [None, {}, {"Sentry": None}])
def test_without_a_list_the_text_stays_as_it_is(nothing):
    assert Names(nothing).restore("century") == "century"


def test_a_misheard_persona_name_changes_the_persona():
    from modules.autonomy.services.brain_parts.speech_react import SpeechReactMixin

    for heard, persona in (("switch century", "sentry"), ("grados moduna geç", "glados")):
        assert SpeechReactMixin._parse_persona_voice_command(Names(MISHEARD[0]).restore(heard))[0] == persona


@pytest.mark.parametrize("_speech, speak", SETTINGS)
def test_each_voice_reads_the_names_its_own_way(_speech, speak):
    speak = speak.get("speak") or speak
    words = (speak.get("tts") or speak)["piper"]["pronunciations"]
    assert _pronounced("Ben SentryBOT, Sentry de diyebilirsin.", words["tr"]) == "Ben Sentri bot, Sentri de diyebilirsin."
    assert _pronounced("I am SentryBOT.", words["en"]) == "I am Sentry bot."
    assert _pronounced("Sentryler geldi", words["tr"]) == "Sentryler geldi"
    assert _pronounced("SentryBOT", {}) == "SentryBOT"


@pytest.mark.parametrize(
    "written, meant",
    [
        ("kitap hesabına bak", "GitHub hesabına bak"),
        ("gitar profilimi aç", "GitHub profilimi aç"),
        ("İtap hesabı nedir", "GitHub hesabı nedir"),
        ("benlikler müzesi kitap io", "benlikler müzesi GitHub io"),
        ("sahibini internette araçtır kimdir", "sahibini internette araştır kimdir"),
        ("kitap önerir misin", "kitap önerir misin"),
        ("gitar çal", "gitar çal"),
        ("kitap hesapla", "kitap hesapla"),
        ("bu bir araçtır", "bu bir araçtır"),
    ],
)
def test_an_ordinary_word_is_wrong_only_beside_certain_others(written, meant):
    settings = yaml.safe_load(Path("config/agent.yaml").read_text(encoding="utf-8"))["speech"]["recognition"]
    assert Names(settings["misheard_names"], settings["misheard_beside"]).restore(written) == meant
