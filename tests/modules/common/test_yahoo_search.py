"""Half of the robot's web searches found nothing: Yahoo answers with one of two layouts and the package knew one."""
from __future__ import annotations

import sys

import pytest

from modules.common import yahoo_search

LINK = "https://rd.search.yahoo.com/_ylt=x/RV=2/RE=1/RO=10/RU=https%3a%2f%2fwww.anitkabir.tsk.tr%2f/RK=2/RS=y-"
FIRST = f"""<html><body><ol><li><div class="dd algo algo-sr relsrch Sr"><div class="compTitle options-toggle">
<a href="{LINK}"><h3 class="title"><span>Anıtkabir - Ana Sayfa</span></h3></a></div>
<div class="compText aAbs"><p>Anıtkabir resmi web sitesi</p></div></div></li></ol></body></html>"""
SECOND = f"""<html><body><section class="reg searchCenterMiddle"><section class="dd fst algo s-algo algo-sr Sr">
<div class="compTitle p-r"><h3 class="title"><a class="s-title" href="{LINK}" aria-label="Anıtkabir - Ana Sayfa">
<span>Anıtkabir</span><span>https://www.anitkabir.tsk.tr</span>Anıtkabir - Ana Sayfa</a></h3></div>
<div class="compText"><p>Anıtkabir resmi web sitesi</p></div>
<section class="dd lst algo s-algo algo-sr Sr"><h3 class="title"><a href="{LINK}2" aria-label="İkinci">x</a></h3>
<div class="compText">Öbür yazı</div></section></section></section></body></html>"""
TROUBLE = "<html><body><p>We had temporary problems searching for web pages.</p></body></html>"


@pytest.fixture()
def pages(monkeypatch):
    """The pages Yahoo answers with, one after the other; nothing goes to the network."""
    yahoo = pytest.importorskip("ddgs.engines.yahoo")
    answers: list = []
    monkeypatch.setattr(yahoo.Yahoo, "request", lambda self, *_a, **_k: answers.pop(0))
    monkeypatch.setattr(yahoo_search, "_BETWEEN_S", 0.0)
    return answers


@pytest.mark.parametrize("page", [FIRST, SECOND], ids=["first layout", "second layout"])
def test_both_layouts_are_read(pages, page):
    pages.append(page)
    first = yahoo_search.search_yahoo("Anıtkabir nerede", 5, 6.0)[0]
    assert first == {
        "title": "Anıtkabir - Ana Sayfa", "url": "https://www.anitkabir.tsk.tr/", "snippet": "Anıtkabir resmi web sitesi"
    }


def test_a_temporary_problem_is_asked_again(pages):
    pages.extend([TROUBLE, None, SECOND])
    assert [hit["title"] for hit in yahoo_search.search_yahoo("Anıtkabir", 5, 6.0)] == ["Anıtkabir - Ana Sayfa", "İkinci"]


def test_it_gives_up_after_three_empty_pages(pages):
    pages.extend([TROUBLE] * 4)
    assert yahoo_search.search_yahoo("Anıtkabir", 5, 6.0) == [] and len(pages) == 1


def test_the_log_says_when_the_package_is_missing(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "ddgs.engines.yahoo", None)
    assert yahoo_search.search_yahoo("Anıtkabir", 5, 6.0) == []
    assert "ddgs is not installed" in caplog.text


def test_the_package_is_on_the_install_list():
    assert "ddgs" in open("modules/agent_core/requirements.txt", encoding="utf-8").read()
