from __future__ import annotations

from difflib import SequenceMatcher
import re
from typing import Optional, Tuple

WAKE_PHRASES: Tuple[str, ...] = (
    "hey mycroft",
    "mycroft",
    "hey sentrybot",
    "hey sentry",
    "sentrybot",
    "sentry",
)

# Unambiguous phonetic mis-transcriptions of "hey mycroft" / "mycroft" across EN/TR STT
UNAMBIGUOUS_PHONETIC_WAKE_PHRASES: Tuple[str, ...] = (
    "hey my craft",
    "my craft",
    "hey maykroft",
    "ey maykroft",
    "maykroft",
    "hey maykıroft",
    "maykıroft",
    "hey mikrost",
    "mikrost",
    "hey micraft",
    "micraft",
)

# Common Google EN/TR STT hallucinations specifically produced by saying "Hey Mycroft".
# Matched ONLY as whole/leading wake echoes (or within a short post-wakeword window).
CONTEXTUAL_PHONETIC_WAKE_PHRASES: Tuple[str, ...] = (
    "hey minecraft",
    "ey minecraft",
    "play minecraft",
    "pay minecraft",
    "a minecraft",
    "minecraft",
    "a microsoft",
    "hey microsoft",
    "my microsoft",
    "hi microsoft",
    "microsoft",
    "am i correct",
    "hey my god",
    "ey my god",
)

# The local recogniser writes "hey microft", "hem mikroft", "hey micro"; matched by likeness, without spaces.
# Without the "hey" it has to be closer, or "Microsoft" and "micro" would count as well.
_WAKE_SOUNDS = {
    "heymycroft": 0.8, "heymicroft": 0.8, "heymaykroft": 0.8,
    "mycroft": 0.9, "microft": 0.9, "mikroft": 0.9, "maykroft": 0.9,
}

# The end of "Mycroft", when a sentence begins a moment too early: "raft sistemi kapat". No Turkish word is among them.
_WAKE_TAIL_RE = re.compile(r"^\s*(?:[ck]?r[aouı]|[ao])ft\b[\s,.:;!?-]*", re.IGNORECASE)

# After its own name these words choose a persona; the name is then no address that can be left out.
_NAME_IS_MEANT = r"(?!['’]|\w|\s+(?:moduna|modu|modunu|mode|karakterine|karakteri|persona|ol\b))"

_ALL_EXACT_PHRASES = WAKE_PHRASES + UNAMBIGUOUS_PHONETIC_WAKE_PHRASES
_WAKE_PHRASE_RE = re.compile(
    r"(?:^|\b)(?:"
    + "|".join(re.escape(p) for p in sorted(_ALL_EXACT_PHRASES, key=len, reverse=True))
    + r")(?:\b|$)",
    re.IGNORECASE,
)
_CONTEXTUAL_PREFIX_RE = re.compile(
    r"^\s*(?:"
    + "|".join(
        re.escape(p)
        for p in sorted(
            _ALL_EXACT_PHRASES + CONTEXTUAL_PHONETIC_WAKE_PHRASES,
            key=len,
            reverse=True,
        )
    )
    + rf"){_NAME_IS_MEANT}[\s,.:;!?-]*",
    re.IGNORECASE,
)
_EXACT_PREFIX_RE = re.compile(
    r"^\s*(?:"
    + "|".join(re.escape(p) for p in sorted(_ALL_EXACT_PHRASES, key=len, reverse=True))
    + rf"){_NAME_IS_MEANT}[\s,.:;!?-]*",
    re.IGNORECASE,
)


def likeness(heard: str, meant: str) -> float:
    """0 to 1: how much two written words sound alike, judged by their letters."""
    return SequenceMatcher(None, heard, meant).ratio()


def _normalize_phonetic(text: str) -> str:
    low = str(text or "").strip().lower()
    low = re.sub(r"[^\w\sçğıöşü]", " ", low)
    return " ".join(low.split())


def contains_wakeword(text: str, *, include_phonetic: bool = False) -> bool:
    lowered = _normalize_phonetic(text)
    if not lowered:
        return False
    phrases = _ALL_EXACT_PHRASES + (CONTEXTUAL_PHONETIC_WAKE_PHRASES if include_phonetic else ())
    return any(re.search(rf"(?:^|\b){re.escape(p)}(?:\b|$)", lowered) for p in phrases)


def strip_wakewords(text: str, *, include_phonetic: bool = False) -> str:
    lowered = str(text or "").strip().lower()
    phrases = _ALL_EXACT_PHRASES + (CONTEXTUAL_PHONETIC_WAKE_PHRASES if include_phonetic else ())
    for phrase in sorted(phrases, key=len, reverse=True):
        lowered = re.sub(rf"(?:^|\b){re.escape(phrase)}(?:\b|$)", " ", lowered, flags=re.IGNORECASE)
    lowered = re.sub(r"\s+", " ", lowered).strip(" ,.:;!?-")
    return " ".join(lowered.split())


def strip_wakeword_prefix(text: str, *, include_phonetic: bool = False) -> str:
    """Strip one or more leading wakeword (or post-wake phonetic variant) prefixes, preserving remainder."""
    out = str(text or "").strip()
    pattern = _CONTEXTUAL_PREFIX_RE if include_phonetic else _EXACT_PREFIX_RE
    while out:
        nxt = pattern.sub("", out, count=1).lstrip(" ,.:;!?-").strip()
        if nxt == out:
            break
        out = nxt
    return out


def after_the_wakeword(text: str) -> Optional[str]:
    """What follows when `text` begins with something that sounds like "Hey Mycroft"; None when it does not."""
    words = _normalize_phonetic(text).split()
    alike, count = max(
        (likeness("".join(words[:n]), sound) - enough, n)
        for n in range(1, min(3, len(words)) + 1)
        for sound, enough in _WAKE_SOUNDS.items()
    ) if words else (-1.0, 0)
    return " ".join(words[count:]) if alike >= 0.0 else None


def without_the_wakeword(text: str) -> str:
    """The command alone, from a sentence that is known to begin with the wake word, however that was written."""
    command = strip_wakeword_prefix(text, include_phonetic=True)
    if command == str(text or "").strip():
        command = after_the_wakeword(text) or command
    return command


def without_the_tail(text: str) -> str:
    """A Turkish command without what is left of the wake word before it."""
    return _WAKE_TAIL_RE.sub("", str(text or ""))


def names_a_topic(text: str) -> bool:
    """ "Minecraft nedir": the game itself, not the wake word taken for it, for that one was "Hey Minecraft"."""
    return bool(re.match(r"\s*(?:minecraft|microsoft)\W+\w", str(text or ""), re.IGNORECASE))


def is_wakeword_echo_transcript(
    text: str,
    *,
    wakeword: str = "",
    recent_wakeword: bool = False,
) -> bool:
    """True when transcript is only a wakeword or an openWakeWord phonetic echo."""
    norm = _normalize_phonetic(text)
    if not norm:
        return False

    rem_exact = strip_wakewords(norm, include_phonetic=False)
    extra = _normalize_phonetic(wakeword)
    if extra:
        rem_exact = _normalize_phonetic(rem_exact.replace(extra, " "))
    if len(rem_exact) < 2:
        return True

    if not recent_wakeword:
        return False

    rem_phonetic = strip_wakewords(norm, include_phonetic=True)
    if extra:
        rem_phonetic = _normalize_phonetic(rem_phonetic.replace(extra, " "))
    if len(rem_phonetic) < 2:
        return True

    words = norm.split()
    if len(words) <= 3:
        for target in ("hey mycroft", "mycroft", "hey sentry", "hey sentrybot"):
            if SequenceMatcher(None, norm, target).ratio() >= 0.72:
                return True
    return False
