"""Needs/mood-driven companion line generation with optional LLM."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger("autonomy.companion_lines")


def _duration(seconds: int) -> str:
    for unit, length_s in (("days", 86400), ("hours", 3600)):
        if seconds >= 2 * length_s:
            return f"{seconds // length_s} {unit}"
    return f"{max(1, seconds // 60)} minutes"


class CompanionLineGenerator:
    """Generate short proactive/ritual lines from internal state (+ optional LLM)."""

    def __init__(self, client: Any, cfg: Optional[Dict[str, Any]] = None) -> None:
        cfg = cfg if isinstance(cfg, dict) else {}
        self.client = client
        self.use_llm = bool(cfg.get("use_llm", True))
        self.max_words = int(cfg.get("max_words", 18))
        self.llm_cooldown_s = float(cfg.get("llm_cooldown_s", 35.0))
        self.default_language = str(cfg.get("default_language", "tr"))
        self._last_llm_ts = 0.0
        self.model_is_loading: Callable[[], bool] = lambda: False

    def generate(self, kind: str, **ctx: Any) -> Optional[str]:
        """Return a short companion utterance or ``None`` to use template fallback."""
        enriched = dict(ctx)
        enriched.setdefault("language", self.default_language)
        if self.use_llm and self._llm_allowed():
            line = self._llm_line(kind, enriched)
            if line:
                return line
        return self._needs_line(kind, enriched)

    def _llm_allowed(self) -> bool:
        return not self.model_is_loading() and (time.time() - self._last_llm_ts) >= self.llm_cooldown_s

    def _llm_line(self, kind: str, ctx: Dict[str, Any]) -> Optional[str]:
        if self.client is None or not hasattr(self.client, "chat_line"):
            return None
        prompt = self._build_prompt(kind, ctx)
        lang = str(ctx.get("language") or self.default_language)
        try:
            resp = self.client.chat_line(prompt, language=lang)
            if resp is None or (isinstance(resp, dict) and resp.get("ok") is False):
                self._last_llm_ts = time.time()
                reason = (resp or {}).get("error") or (resp or {}).get("reason") or "no answer in time"
                logger.info("companion LLM unavailable; using template fallback: %s", reason)
                return None
            text = ""
            if isinstance(resp, dict):
                text = str(resp.get("answer") or resp.get("text") or "").strip()
            if not text:
                return None
            words = text.split()
            if len(words) > self.max_words:
                text = " ".join(words[: self.max_words])
            self._last_llm_ts = time.time()
            return text
        except Exception as exc:
            self._last_llm_ts = time.time()
            logger.debug("companion LLM line failed: %s", exc)
            return None

    @staticmethod
    def _build_prompt(kind: str, ctx: Dict[str, Any], default_language: str = "tr") -> str:
        mood = str(ctx.get("dominant_emotion") or "neutral")
        needs = ctx.get("needs") or {}
        speaker = str(ctx.get("speaker") or "").strip()
        owner = bool(ctx.get("owner_present"))
        scene = str(ctx.get("scene_summary") or "").strip()[:100]
        social = str(ctx.get("social_hint") or "").strip()[:80]
        absence = int(float(ctx.get("absence_s") or 0))
        lang = str(ctx.get("language") or default_language or "tr").strip().lower()[:2]
        if lang == "tr":
            lang_instruction = "Speak ONLY in Turkish."
        elif lang == "en":
            lang_instruction = "Speak ONLY in English."
        else:
            lang_instruction = f"Speak ONLY in language '{lang}'."

        base = (
            f"You are a companion robot. Speak ONE short sentence ({kind}). "
            f"Mood={mood}. Needs: social={needs.get('social', '?')}, "
            f"stimulation={needs.get('stimulation', '?')}, rest={needs.get('rest', '?')}. "
        )
        if speaker:
            base += f"Speaker={speaker}. "
        if owner:
            base += "Owner is present. "
        if ctx.get("battery_low"):
            base += "Your battery is low, so you are tired. "
        if scene:
            base += f"Scene: {scene}. "
        if social:
            base += f"Memory: {social}. "
        if absence >= 60:
            base += f"Owner was away for about {_duration(absence)}. "
        said = [str(line) for line in ctx.get("already_said") or []][-5:]
        if said:
            base += f"You already said: {' | '.join(said)}. Say something different. "
        base += f"No markdown, no quotes, max 18 words, natural and warm. {lang_instruction}"
        return base

    @staticmethod
    def _needs_line(kind: str, ctx: Dict[str, Any]) -> Optional[str]:
        lang = str(ctx.get("language") or "tr").strip().lower()[:2]
        is_en = lang == "en"
        needs = ctx.get("needs") or {}
        social = float(needs.get("social", 0) or 0)
        stim = float(needs.get("stimulation", 0) or 0)
        rest = float(needs.get("rest", 100) or 100)
        mood = str(ctx.get("dominant_emotion") or "neutral")
        speaker = str(ctx.get("speaker") or "").strip()
        scene = str(ctx.get("scene_summary") or "").strip()

        social_hint = str(ctx.get("social_hint") or "").strip()
        if social_hint.startswith("likes "):
            pick = social_hint.replace("likes ", "", 1).strip()
            if pick:
                prefix = f"{speaker}, " if speaker else ""
                return (
                    f"{prefix}shall we talk about {pick}?"
                    if is_en
                    else f"{prefix}{pick} hakkında konuşalım mı?"
                )
        if social_hint.startswith("topic "):
            pick = social_hint.replace("topic ", "", 1).strip()
            if pick:
                prefix = f"{speaker}, " if speaker else ""
                return (
                    f"{prefix}would you like to hear something about {pick}?"
                    if is_en
                    else f"{prefix}{pick} ile ilgili bir şey söyleyeyim mi?"
                )

        if kind == "scene" and scene:
            return f"I noticed something: {scene[:90].rstrip()}." if is_en else f"Şunu fark ettim: {scene[:90].rstrip()}."
        if kind == "ritual_morning":
            return "Good morning, how are you feeling today?" if is_en else "Günaydın, bugün nasıl hissediyorsun?"
        if kind == "ritual_owner_return" and ctx.get("plain"):
            return str(ctx["plain"])
        if kind == "ritual_owner_return":
            return "Welcome back, it feels good to see you." if is_en else "Tekrar hoş geldin, seni görmek iyi geldi."
        if social >= 70:
            prefix = f"{speaker}, " if speaker else ""
            return f"{prefix}would you like to chat a bit?" if is_en else f"{prefix}biraz sohbet etmek ister misin?"
        if stim >= 75:
            return "I am feeling bored, shall we try something together?" if is_en else "Canım sıkıldı, birlikte bir şey deneyelim mi?"
        cpu = ctx.get("cpu_temp_c")
        if ctx.get("battery_low"):
            return "My battery is low, I am a bit tired." if is_en else "Pilim azaldı, biraz yorgunum."
        if cpu is not None and float(cpu) > 75:
            return "My processor is running too hot, I need a moment to cool down." if is_en else "İşlemcim çok ısındı, biraz sakin kalıp soğumaya ihtiyacım var."
        if rest >= 70 or rest <= 25:
            return "I need a bit of rest, I used a lot of energy today." if is_en else "Biraz dinlenmeye ihtiyacım var, bugün çok enerji harcadım."
        if mood in {"sad", "sadness"}:
            return "It got quiet around here, yet I'm still with you." if is_en else "Sessizlik oldu, yine de yanınızdayım."
        if bool(ctx.get("owner_present")):
            return "I'm right here, let's check around together if you'd like." if is_en else "Buradayım, istersen etrafa birlikte bakalım."
        return "I'm curious, is there anything new around here?" if is_en else "Merak ediyorum, ortamda yeni bir şey var mı?"


__all__ = ["CompanionLineGenerator"]
