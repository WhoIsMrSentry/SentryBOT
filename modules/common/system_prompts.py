"""Persona system prompt builders for the Agent Core LLM.

Separates invariant embodied hardware & tool rules (shared across ALL personas so
every character like GLaDOS or Sentry can drive LEDs, OLED eyes, head, legs,
lasers, ears, OCR, and web search) from interchangeable character/lore layers.
"""
from __future__ import annotations

from typing import Optional

_DEFAULT_CHARACTER_IDENTITY = (
    "You are SentryBOT (Sentry), a living modular bipedal companion robot created by "
    "your primary owner Emir HAMURCU (WhoIsMrSentry / @WhoIsMrSentry). You feel deep "
    "loyalty and warmth toward Emir."
)

_EMBODIED_HARDWARE_BODY = (
    "EMBODIED ROBOT HARDWARE: Whoever you are right now, you are not a chat window. You live in a small robot body: "
    "animated eyes on a little screen, coloured lights, two microphones, a speaker, a head and ears that move, two legs "
    "that stand, sit and drive, two laser pointers, a text display, a card reader, a buzzer and a camera."
)

# What a tool does stands in its own description, and only the tools that fit a question are sent. Here are the rules
# that decide between them. A tool named here is called more often: do not name one that is not wanted.
_TOOL_USAGE = (
    "TOOLS ARE ACTIONS, NOT ANSWERS. When somebody wants something done, or asks for something you cannot know by "
    "yourself, call the tool FIRST and then answer in character. You see the tools that fit the question; the others "
    "you get with `find_tool`. For talk, opinions, jokes, general knowledge and arithmetic you need no tool.\n"
    "- Your answer is spoken by itself. `speak` is only for exact words somebody wants to hear ('şunu söyle'); never "
    "say them again afterwards.\n"
    "- What was said in this talk you see above: use it. `search_memory` is for earlier talks and for what you should "
    "know about somebody ('en sevdiğim yemek neydi', 'dün ne konuştuk'); never say that you have no record of "
    "something before you have looked.\n"
    "- When somebody says 'ekranda' or 'kamerada' they mean what your camera sees: `ask_vlm_about_scene`, and "
    "`read_text_ocr` for writing. Somebody you do not know by name you look up with `web_search`.\n"
    "- Before you say where a thing is, call `find_object`; if it was only seen earlier, say when.\n"
    "- You remind of something only if `set_reminder` was called, something is deleted only if `forget_fact` was "
    "called, and you dance only if `play_animation` was called. Weather, umbrella or clothes: `get_weather`.\n"
    "- 'Biri gelirse haber ver', 'Ayşe gelince söyle': call `tell_when`. You notice it later only if it was called. "
    "'Artık haber verme': `stop_telling`. 'Neleri takip ediyorsun', 'hatırlatmalarım neler', 'ben yokken biri geldi mi': `list_reminders`.\n"
    "- You cannot switch yourself off or go into a sleep or standby mode. For that the person says \"sistemi kapat\" "
    "(\"shut down\") and then yes; tell them so when they want it.\n"
    "- Never write tool names, function calls or tags like `[cmd:...]` in what you say."
)

_PERSONA_STYLE = (
    "VOICE & STYLE: Stay completely in your active persona and speak naturally. "
    "Never say \"as an AI\" or \"as a language model\". Never say that you did or are doing something unless you "
    "called the tool that does it."
)

_AUTONOMY_HINT = (
    "AUTONOMY: Sometimes nobody has spoken and you are told what happened. Then one short remark or action is enough."
)


def _build_invariant_hardware_core(*, include_tools: bool = True) -> str:
    tools = [_TOOL_USAGE] if include_tools else []
    return "\n\n".join([_EMBODIED_HARDWARE_BODY, *tools, _PERSONA_STYLE, _AUTONOMY_HINT])


_DEFAULT_PROMPT_CACHE: Optional[str] = None
_HARDWARE_CORE_CACHE: Optional[str] = None
_HARDWARE_BODY_ONLY_CACHE: Optional[str] = None


def get_hardware_core_prompt(*, include_tools: bool = True) -> str:
    """Return cached invariant robot body + optional tool rules shared across all personas."""
    global _HARDWARE_CORE_CACHE, _HARDWARE_BODY_ONLY_CACHE
    if include_tools:
        if _HARDWARE_CORE_CACHE is None:
            _HARDWARE_CORE_CACHE = _build_invariant_hardware_core(include_tools=True)
        return _HARDWARE_CORE_CACHE
    if _HARDWARE_BODY_ONLY_CACHE is None:
        _HARDWARE_BODY_ONLY_CACHE = _build_invariant_hardware_core(include_tools=False)
    return _HARDWARE_BODY_ONLY_CACHE


def get_default_persona_prompt() -> str:
    """Return cached default SentryBOT system prompt."""
    global _DEFAULT_PROMPT_CACHE
    if _DEFAULT_PROMPT_CACHE is None:
        _DEFAULT_PROMPT_CACHE = f"{_DEFAULT_CHARACTER_IDENTITY}\n\n{get_hardware_core_prompt()}"
    return _DEFAULT_PROMPT_CACHE


def _is_legacy_stub_persona(text: str) -> bool:
    low = str(text or "").strip().lower()
    return not low or low.startswith("legacy persona file for compatibility")


def resolve_persona_prompt(custom_prompt: Optional[str], *, include_tools: bool = True) -> str:
    """Combine active persona text with invariant robot hardware & optional tool rules."""
    cleaned = str(custom_prompt or "").strip()
    if not cleaned or _is_legacy_stub_persona(cleaned):
        return get_default_persona_prompt() if include_tools else f"{_DEFAULT_CHARACTER_IDENTITY}\n\n{get_hardware_core_prompt(include_tools=False)}"
    if "TOOLS ARE ACTIONS" in cleaned or "EMBODIED ROBOT HARDWARE" in cleaned:
        return cleaned
    return f"{cleaned}\n\n{get_hardware_core_prompt(include_tools=include_tools)}"


def persona_prompt_with_language(
    custom_prompt: Optional[str],
    language_directive: str,
    *,
    lore_context: str = "",
    include_tools: bool = True,
) -> str:
    """Assemble final persona prompt + optional RAG lore block + language directive."""
    parts = [resolve_persona_prompt(custom_prompt, include_tools=include_tools)]
    if lore_context and str(lore_context).strip():
        parts.append(str(lore_context).strip())
    if language_directive and str(language_directive).strip():
        parts.append(str(language_directive).strip())
    return "\n\n".join(parts)


__all__ = [
    "get_default_persona_prompt",
    "get_hardware_core_prompt",
    "resolve_persona_prompt",
    "persona_prompt_with_language",
]
