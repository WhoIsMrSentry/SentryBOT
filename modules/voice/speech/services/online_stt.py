"""Online STT (Speech-to-Text) module using Google Speech Recognition (free, multi-language, no LLM quota)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, as_completed
import logging
from typing import Any, Dict, List, Optional, Tuple

try:
    import speech_recognition as sr
except ImportError:
    sr = None  # type: ignore

logger = logging.getLogger("speech.online_stt")

_DEFAULT_OPERATION_TIMEOUT_S = 6.0
_DEFAULT_MULTILANG_TIMEOUT_S = 7.5


def _ensure_recognizer_timeout(recognizer: Any, timeout_s: float = _DEFAULT_OPERATION_TIMEOUT_S) -> Any:
    if recognizer is not None and getattr(recognizer, "operation_timeout", None) is None:
        try:
            recognizer.operation_timeout = float(timeout_s)
        except Exception:
            pass
    return recognizer


_recognizer = _ensure_recognizer_timeout(sr.Recognizer() if sr is not None else None)

# Map standard 2-letter codes to full BCP-47 language tags for Google STT
_LANG_TAG_MAP = {
    "tr": "tr-TR",
    "en": "en-US",
    "de": "de-DE",
    "es": "es-ES",
    "fr": "fr-FR",
    "it": "it-IT",
    "ru": "ru-RU",
    "ar": "ar-SA",
}


def _normalize_lang_tag(code: str) -> str:
    cleaned = str(code or "").strip()
    if not cleaned:
        return "tr-TR"
    if "-" in cleaned or "_" in cleaned:
        return cleaned.replace("_", "-")
    return _LANG_TAG_MAP.get(cleaned.lower(), f"{cleaned.lower()}-{cleaned.upper()}")


def transcribe_single_language(
    audio_data: Any,
    lang_tag: str,
) -> Tuple[str, str]:
    """Transcribe single audio data for a given language tag."""
    if _recognizer is None:
        return "", lang_tag
    _ensure_recognizer_timeout(_recognizer)
    try:
        text = _recognizer.recognize_google(audio_data, language=lang_tag)
        return str(text or "").strip(), lang_tag
    except getattr(sr, "UnknownValueError", Exception):
        return "", lang_tag
    except (getattr(sr, "RequestError", Exception), TimeoutError) as e:
        logger.warning("Google STT network/timeout error for %s: %s", lang_tag, e)
        return "", lang_tag
    except Exception as exc:
        logger.debug("Google STT error for %s: %s", lang_tag, exc)
        return "", lang_tag


def transcribe_google_multilang(
    pcm_bytes: bytes,
    samplerate: int = 16000,
    languages: Optional[List[str]] = None,
    default_lang: str = "tr",
    timeout_s: float = _DEFAULT_MULTILANG_TIMEOUT_S,
) -> Tuple[str, str]:
    """Transcribe PCM audio across multiple candidate languages and pick the best transcript and detected language.

    Returns:
        tuple[str, str]: (best_text, detected_language_code e.g. 'tr' or 'en')
    """
    if _recognizer is None or not pcm_bytes or len(pcm_bytes) < 1600:
        return "", default_lang

    from modules.voice.speech.services.stt_language import _detect_language, _transcript_score

    lang_list = languages or ["tr", "en"]
    if default_lang not in lang_list:
        lang_list = [default_lang] + [l for l in lang_list if l != default_lang]

    seen: set[str] = set()
    tags_to_query: List[str] = []
    for l in lang_list:
        tag = _normalize_lang_tag(l)
        if tag not in seen:
            seen.add(tag)
            tags_to_query.append(tag)

    audio_data = sr.AudioData(pcm_bytes, sample_rate=samplerate, sample_width=2)
    if len(tags_to_query) > 1 and hasattr(audio_data, "get_flac_data") and callable(getattr(audio_data, "get_flac_data", None)):
        try:
            conv_rate = None if getattr(audio_data, "sample_rate", samplerate) >= 8000 else 8000
            cached_flac = audio_data.get_flac_data(convert_rate=conv_rate, convert_width=2)
            audio_data.get_flac_data = lambda *_a, **_kw: cached_flac  # type: ignore[method-assign]
        except Exception as exc:
            logger.debug("Single-pass FLAC pre-encode skipped: %s", exc)
    candidates: Dict[str, str] = {}
    overall_timeout = max(0.05, float(timeout_s))

    executor = ThreadPoolExecutor(max_workers=min(4, len(tags_to_query)))
    futures = {
        executor.submit(transcribe_single_language, audio_data, tag): tag
        for tag in tags_to_query
    }
    try:
        for fut in as_completed(futures, timeout=overall_timeout):
            try:
                text, tag = fut.result()
                if text:
                    short_code = tag.split("-")[0].lower()
                    candidates[short_code] = text
            except Exception as e:
                logger.debug("Multi-lang STT worker failed: %s", e)
    except (FuturesTimeoutError, TimeoutError):
        logger.warning(
            "Google STT timed out after %.1fs; releasing listener with %d partial candidate(s).",
            overall_timeout,
            len(candidates),
        )
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    if not candidates:
        return "", default_lang

    if len(candidates) == 1:
        lang_code, text = next(iter(candidates.items()))
        logger.info("Google STT single result: [%s] %r", lang_code, text)
        return text, lang_code

    best_lang = default_lang
    best_text = ""
    best_score = -999.0

    for lang, text in candidates.items():
        score = _transcript_score(text, lang, default_lang=default_lang)
        logger.info("Google STT candidate: [%s] %r (score=%.2f)", lang, text, score)
        if score > best_score:
            best_score = score
            best_lang = lang
            best_text = text

    if not best_text:
        first_lang, first_text = next(iter(candidates.items()))
        return first_text, first_lang

    detected_lang = _detect_language(best_text, default=best_lang)
    # Never tag a primary-decoder transcript with independent Turkish cues as non-Turkish.
    if best_lang == default_lang and detected_lang != best_lang:
        from modules.voice.speak.services.lang_detect import extract_language_signals

        sig = extract_language_signals(best_text)
        alt_score = _transcript_score(best_text, detected_lang, default_lang=default_lang)
        if best_score >= alt_score or (sig["has_independent_tr"] and sig["strong_en_hits"] < 2):
            detected_lang = best_lang
    logger.info("Google STT winner: [%s] %r (detected=%s score=%.2f)", best_lang, best_text, detected_lang, best_score)
    return best_text, detected_lang
