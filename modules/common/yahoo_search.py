"""Yahoo's result page through the `ddgs` package, which knows only one of the two layouts Yahoo answers with.

The other services of that package ask "are you a robot?" (Brave, DuckDuckGo, Startpage) or cut the line (Mojeek),
and its own choice among them is random, so half of the searches found nothing.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List

logger = logging.getLogger("common.yahoo_search")

_SECOND_LAYOUT_ITEMS = "//section[contains(@class, 's-algo')]"
_TRIES, _BETWEEN_S = 3, 0.4
# The page does not close its sections, so every one holds all that follow: only the first of each counts.
_SECOND_LAYOUT = {
    "title": "string((.//h3//a/@aria-label)[1])",
    "href": "string((.//h3//a/@href)[1])",
    "body": "string((.//div[contains(@class, 'compText')])[1])",
}


def _engine(timeout_s: float) -> Any:
    from ddgs.engines.yahoo import Yahoo  # type: ignore

    class BothLayouts(Yahoo):
        def extract_results(self, html_text: str) -> List[Any]:
            found = super().extract_results(html_text)
            if found:
                return found
            for item in self.extract_tree(html_text).xpath(_SECOND_LAYOUT_ITEMS):
                result = self.result_type()
                for key, path in _SECOND_LAYOUT.items():
                    setattr(result, key, " ".join(item.xpath(path).split()))
                found.append(result)
            return found

    return BothLayouts(timeout=max(1, int(timeout_s)))


def search_yahoo(query: str, max_results: int, timeout_s: float) -> List[Dict[str, str]]:
    """Asked again when nothing came: now and then Yahoo answers "we had temporary problems"."""
    try:
        engine = _engine(timeout_s)
    except ImportError:
        logger.warning("web search is weak: the package ddgs is not installed")
        return []
    ends_at = time.monotonic() + timeout_s
    for number in range(_TRIES):
        if number:
            time.sleep(_BETWEEN_S)
        if time.monotonic() > ends_at:
            break
        hits = engine.search(query) or []
        found = [{"title": hit.title, "url": hit.href, "snippet": hit.body} for hit in hits if hit.title and hit.href]
        if found:
            return found[:max_results]
    return []


__all__ = ["search_yahoo"]
