"""Shared headless web search and SSRF-safe HTML text extractor.

Runs without any headless browser (Chromium/Playwright) for Raspberry Pi 5.
Searches through `ddgs` (see `yahoo_search`) and Wikipedia; reads pages with `trafilatura` / `beautifulsoup4`
when installed and always with standard-library HTML parsing + `requests`.
"""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from html.parser import HTMLParser
import ipaddress
import logging
import re
import socket
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from modules.common.yahoo_search import search_yahoo

logger = logging.getLogger("common.web_extractor")

_BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".localhost", ".arpa")
_STRIP_SECTIONS = ("##  Gallery", "## Gallery", "##  Trivia", "## Trivia", "##  References", "## References")
_SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "footer", "aside", "header", "form"})
_BLOCK_TAGS = frozenset({"p", "div", "section", "article", "li", "tr", "blockquote", "pre", "br", "hr"})
_HEADING_TAGS = {"h1": "# ", "h2": "## ", "h3": "### ", "h4": "#### "}


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_url(url: str, *, resolve_dns: bool = True) -> Tuple[bool, str]:
    """Validate URL scheme and guard against SSRF to local/private networks."""
    raw = str(url or "").strip()
    if not raw:
        return False, "URL is empty"
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        return False, f"Unsupported scheme '{parsed.scheme}'"
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "Missing hostname"
    if host == "localhost" or any(host.endswith(suf) for suf in _BLOCKED_HOST_SUFFIXES):
        return False, f"Blocked private hostname '{host}'"
    try:
        ipaddress.ip_address(host)
        if not _is_public_ip(host):
            return False, f"Blocked non-public IP '{host}'"
        return True, ""
    except ValueError:
        pass
    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 80, type=socket.SOCK_STREAM)
            ips = {info[4][0] for info in infos if info and info[4]}
            if not ips:
                return False, f"Could not resolve hostname '{host}'"
            for ip_addr in ips:
                if not _is_public_ip(ip_addr):
                    return False, f"Hostname '{host}' resolved to non-public IP '{ip_addr}'"
        except OSError as exc:
            return False, f"DNS lookup failed for '{host}': {exc}"
    return True, ""


class _ReadableHTMLParser(HTMLParser):
    """Lightweight stdlib HTML-to-Markdown text extractor."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: List[str] = []
        self._in_title = False
        self.title = ""

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "title":
            self._in_title = True
        elif t in _HEADING_TAGS:
            self._parts.append(f"\n\n{_HEADING_TAGS[t]}")
        elif t == "li":
            self._parts.append("\n- ")
        elif t in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if t == "title":
            self._in_title = False
        elif t in _HEADING_TAGS or t in {"p", "article", "section"}:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title and not self.title:
            self.title = " ".join(data.split()).strip()
        text = " ".join(data.split())
        if text:
            self._parts.append(f"{text} ")

    def get_text(self) -> str:
        joined = "".join(self._parts)
        joined = re.sub(r"[ \t]+\n", "\n", joined)
        joined = re.sub(r"\n{3,}", "\n\n", joined)
        return joined.strip()


def extract_html_title(html: str) -> str:
    """Extract and normalize a clean page title (stripping Portal Wiki suffix)."""
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", str(html or ""))
    if not m:
        return ""
    import html as html_mod

    title = " ".join(html_mod.unescape(m.group(1)).split()).strip()
    for suffix in (" - Portal Wiki", " - Combine OverWiki", " - Wikipedia"):
        if title.endswith(suffix):
            title = title[: -len(suffix)].strip()
    return title


def trim_mediawiki_tail(markdown: str) -> str:
    """Trim noisy trailing sections such as Gallery/Trivia/References on Wiki pages."""
    text = str(markdown or "")
    match = re.search(r"(?im)^#{1,3}\s+(?:Gallery|Trivia|References)\b", text)
    if match and match.start() > 15:
        return text[: match.start()].strip()
    for marker in _STRIP_SECTIONS:
        idx = text.find(marker)
        if idx > 15:
            text = text[:idx]
    return text.strip()


def extract_readable_text(
    html: str,
    *,
    url: str = "",
    max_chars: int = 8000,
    strip_mediawiki_noise: bool = False,
) -> str:
    """Extract clean Markdown/plain text from raw HTML without browser dependencies."""
    raw = str(html or "")
    if not raw.strip():
        return ""

    target_html = raw
    if strip_mediawiki_noise:
        try:
            from bs4 import BeautifulSoup  # type: ignore

            soup = BeautifulSoup(raw, "html.parser")
            mw = soup.find("div", {"id": "mw-content-text"})
            if mw is not None:
                target_html = str(mw)
        except Exception:
            mw_idx = raw.find('id="mw-content-text"')
            if mw_idx >= 0:
                start = raw.rfind("<div", 0, mw_idx)
                end_footer = raw.find('<div class="printfooter"', mw_idx)
                if start >= 0:
                    target_html = raw[start:end_footer] if end_footer > start else raw[start:]

    extracted = ""
    try:
        import trafilatura  # type: ignore

        extracted = trafilatura.extract(
            target_html,
            url=url or None,
            output_format="markdown",
            include_links=False,
            favor_precision=True,
        ) or ""
    except Exception:
        extracted = ""

    if not extracted:
        try:
            from bs4 import BeautifulSoup  # type: ignore

            soup = BeautifulSoup(target_html, "html.parser")
            mw = soup.find("div", {"id": "mw-content-text"})
            if mw is not None:
                target_html = str(mw)
            else:
                for tag_name in ("main", "article"):
                    node = soup.find(tag_name)
                    if node is not None:
                        target_html = str(node)
                        break
        except Exception:
            pass
        parser = _ReadableHTMLParser()
        try:
            parser.feed(target_html)
            parser.close()
        except Exception:
            pass
        extracted = parser.get_text()

    if strip_mediawiki_noise and extracted:
        extracted = re.sub(r"(?im)^\s*Click to listen\s*$\n?", "", extracted)
        extracted = trim_mediawiki_tail(extracted)

    cleaned = re.sub(r"\n{3,}", "\n\n", extracted).strip()
    if max_chars > 0 and len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "..."
    return cleaned


def fetch_url_text(
    url: str,
    *,
    timeout_s: float = 8.0,
    max_chars: int = 6000,
    strip_mediawiki_noise: bool = False,
    resolve_dns: bool = True,
) -> Dict[str, Any]:
    """Fetch a public webpage over HTTP and return clean extracted text."""
    ok, err = validate_public_url(url, resolve_dns=resolve_dns)
    if not ok:
        return {"ok": False, "url": url, "error": err, "text": ""}

    try:
        import requests

        headers = {"User-Agent": "SentryBOT/5.0 (+headless-research; no-browser)"}
        resp = requests.get(url, headers=headers, timeout=float(timeout_s), allow_redirects=True)
        final_url = str(getattr(resp, "url", "") or url)
        ok_final, err_final = validate_public_url(final_url, resolve_dns=resolve_dns)
        if not ok_final:
            return {"ok": False, "url": final_url, "error": f"Redirect blocked: {err_final}", "text": ""}
        if resp.status_code != 200:
            return {"ok": False, "url": final_url, "error": f"HTTP {resp.status_code}", "text": ""}
        ctype = str(resp.headers.get("Content-Type", "text/html")).lower()
        body = resp.text[:250_000]
        title = ""
        if "text/plain" in ctype or "text/markdown" in ctype or url.lower().endswith((".txt", ".md")):
            text = body.strip()
            if max_chars > 0 and len(text) > max_chars:
                text = text[:max_chars].rstrip() + "..."
        else:
            title = extract_html_title(body)
            text = extract_readable_text(
                body,
                url=final_url,
                max_chars=max_chars,
                strip_mediawiki_noise=strip_mediawiki_noise,
            )
        return {"ok": bool(text), "url": final_url, "title": title, "text": text, "chars": len(text)}
    except Exception as exc:
        return {"ok": False, "url": url, "error": str(exc), "text": ""}


_SEARCH_FILLER_TOKENS = frozenset({
    "kimdir", "nedir", "nerede", "nasıl", "nasil", "ne", "kim", "yaratıcı", "yaratici",
    "yaratıcın", "yaraticin", "yaratıcının", "yaraticinin", "internette", "internetten",
    "webde", "araştır", "arastir", "ara", "bul", "hakkında", "hakkinda", "tanıt", "tanit",
    "biography", "who", "is", "are", "was", "made", "created", "creator", "search",
    "find", "about", "the", "of", "in", "on", "for", "web", "google",
})


def _simplify_search_query(query: str) -> str:
    """Strip conversational question filler to recover core names/entities."""
    words = [w.strip(".,?!:;\"'()[]") for w in str(query or "").split()]
    kept = [w for w in words if w and w.lower() not in _SEARCH_FILLER_TOKENS]
    simplified = " ".join(kept).strip()
    if simplified and simplified.lower() != str(query or "").strip().lower():
        return simplified
    return ""


def _wiki_hit_relevant(query: str, title: str, snippet: str) -> bool:
    q_tokens = [t for t in re.findall(r"[a-zA-Z0-9çğıöşüÇĞİÖŞÜ]{3,}", str(query or "").lower())]
    if len(q_tokens) < 2:
        return True
    haystack = f"{title} {snippet}".lower()
    matched = sum(1 for tok in set(q_tokens) if tok in haystack)
    return matched >= min(2, len(set(q_tokens)))


def _search_wikipedia_api(query: str, max_results: int, timeout_s: float) -> List[Dict[str, str]]:
    import requests

    for lang in ("tr", "en"):
        try:
            resp = requests.get(
                f"https://{lang}.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "srlimit": max_results,
                    "utf8": "1",
                    "format": "json",
                },
                headers={"User-Agent": "SentryBOT/5.0"},
                timeout=timeout_s,
            )
            if resp.status_code != 200:
                continue
            hits = ((resp.json() or {}).get("query") or {}).get("search") or []
            if not hits:
                continue
            out: List[Dict[str, str]] = []
            for h in hits:
                title = str(h.get("title", "")).strip()
                snippet = re.sub(r"<[^>]+>", " ", str(h.get("snippet", "")))
                snippet = " ".join(snippet.split())
                if not _wiki_hit_relevant(query, title, snippet):
                    continue
                page_url = f"https://{lang}.wikipedia.org/wiki/{title.replace(' ', '_')}"
                out.append({"title": title, "url": page_url, "snippet": snippet})
                if len(out) >= max_results:
                    break
            if out:
                return out
        except Exception:
            continue
    return []


_Hits = List[Dict[str, str]]
_BETTER_SOURCE_S = 1.0  # a better source gets this long once another one has an answer


def _found(answer: "Future[Optional[_Hits]]") -> Optional[_Hits]:
    try:
        return answer.result()
    except Exception as exc:
        logger.debug("a search source failed: %r", exc)
        return None


def _best_answer(searches: List[Callable[[], Optional[_Hits]]], timeout_s: float) -> Tuple[int, _Hits]:
    """Ask every source at once, best source first in the list. Returns its number and what it found."""
    pool = ThreadPoolExecutor(max_workers=len(searches), thread_name_prefix="web-search")
    answers = [pool.submit(search) for search in searches]
    pool.shutdown(wait=False)
    ends_at, somebody_knows = time.monotonic() + timeout_s, False
    while True:
        open_ones = [answer for answer in answers if not answer.done()]
        found = next(((number, hits) for number, answer in enumerate(answers) if answer.done() and (hits := _found(answer))), None)
        better_may_come = any(not answer.done() for answer in answers[: found[0]]) if found else bool(open_ones)
        if found and not somebody_knows:
            somebody_knows, ends_at = True, min(ends_at, time.monotonic() + _BETTER_SOURCE_S)
        left_s = ends_at - time.monotonic()
        if not better_may_come or left_s <= 0.0:
            return found or (-1, [])
        wait(open_ones, timeout=left_s, return_when=FIRST_COMPLETED)


def search_web_headless(
    query: str,
    *,
    max_results: int = 5,
    timeout_s: float = 6.0,
) -> Dict[str, Any]:
    """Headless web search optimized for Raspberry Pi 5 (no Chromium/Playwright).

    Somebody waits for the answer: every source is asked at once, and after `timeout_s` the search is over.
    """
    q = str(query or "").strip()
    if not q:
        return {"ok": False, "error": "empty query", "results": []}
    limit, timeout_s = max(1, min(10, int(max_results))), float(timeout_s)
    searches = [
        ("yahoo", q, lambda: search_yahoo(q, limit, timeout_s)),
        ("wikipedia_api", q, lambda: _search_wikipedia_api(q, limit, timeout_s)),
    ]
    simplified = _simplify_search_query(q)
    if simplified:
        searches.insert(1, ("yahoo", simplified, lambda: search_yahoo(simplified, limit, timeout_s)))
        searches.append(("wikipedia_api", simplified, lambda: _search_wikipedia_api(simplified, limit, timeout_s)))

    number, hits = _best_answer([search for _, _, search in searches], timeout_s)
    if hits:
        backend, words, _ = searches[number]
        return {"ok": True, "backend": backend, "query": words, "results": hits[:limit]}
    return {"ok": False, "backend": "none", "query": q, "results": [], "error": "No search backend returned results"}


__all__ = [
    "extract_readable_text",
    "fetch_url_text",
    "search_web_headless",
    "trim_mediawiki_tail",
    "validate_public_url",
]
