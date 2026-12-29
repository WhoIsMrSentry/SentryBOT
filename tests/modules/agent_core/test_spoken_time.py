"""When and of what: reminder sentences read without a language model."""
from __future__ import annotations

from datetime import datetime

import pytest

from modules.agent_core.services.spoken_time import read
from modules.common.spoken_numbers import all_digits

NOW = datetime(2026, 12, 27, 16, 30)  # a Sunday


@pytest.mark.parametrize(("said", "arguments"), [
    ("10 dakika sonra çayı ocaktan almamı hatırlat", {"text": "çayı ocaktan al", "in_minutes": 10}),
    ("on dakikalık zamanlayıcı kur", {"text": "", "in_minutes": 10}),
    ("bir buçuk saat sonra annemi aramamı hatırlat", {"text": "annemi ara", "in_minutes": 90}),
    ("2 saat 15 dakika sonra fırını kapatmayı hatırlat", {"text": "fırını kapat", "in_minutes": 135}),
    ("yarım saat sonra beni uyandır", {"text": "uyan", "in_minutes": 30}),
    ("20 saniye sonra haber ver", {"text": "", "in_seconds": 20}),
    ("yarın sabah sekizde ilacımı içmemi hatırlat", {"text": "ilacımı iç", "at": "08:00", "day": "2026-12-28"}),
    ("saat sekizde haberleri hatırlat", {"text": "haberleri", "at": "20:00", "day": "2026-12-27"}),
    ("saat sekiz buçukta uyandır beni", {"text": "uyan", "at": "08:30", "day": "2026-12-28"}),
    ("saat onda yatmamı hatırlat", {"text": "yat", "at": "22:00", "day": "2026-12-27"}),
    ("gece on ikide hatırlat", {"text": "", "at": "00:00", "day": "2026-12-28"}),
    ("akşam 7'de çöpü çıkarmayı hatırlat", {"text": "çöpü çıkar", "at": "19:00", "day": "2026-12-27"}),
    ("cuma günü 14:30'da toplantıyı hatırlat", {"text": "toplantıyı", "at": "14:30", "day": "2027-01-01"}),
    ("her sabah yedide uyandır", {"text": "uyan", "at": "07:00", "every_day": True}),
    ("in 10 minutes remind me to call mom", {"text": "call mom", "in_minutes": 10}),
    ("remind me tomorrow at 8 pm to feed the cat", {"text": "feed the cat", "at": "20:00", "day": "2026-12-28"}),
    ("wake me up at 7 am", {"text": "wake up", "at": "07:00", "day": "2026-12-28"}),
])
def test_reads_the_time_and_the_subject(said, arguments) -> None:
    assert read(said, NOW).arguments == arguments


@pytest.mark.parametrize("said", ["yarın hatırlat", "8'e çeyrek kala hatırlat", "her 10 dakikada bir su içmemi hatırlat", "", "beni ara"])
def test_does_not_guess_a_time(said) -> None:
    assert read(said, NOW) is None


def test_says_the_time_it_understood() -> None:
    assert read("yarın sabah sekizde hatırlat", NOW).when_tr == "yarın saat 08:00"
    assert read("1 saat 5 dakika sonra hatırlat", NOW).when_en == "in 1 hour 5 minutes"
    assert read("cuma günü 14:30'da hatırlat", NOW).when_tr == "01.01 günü saat 14:30"


def test_number_words_but_not_words_that_look_like_them() -> None:
    assert all_digits("saat sekizde") == "saat 8'de" and all_digits("sesini yüzde kırk yap") == "sesini yüzde 40 yap"
    assert all_digits("ona söyle, biri geldi") == "ona söyle, biri geldi"
