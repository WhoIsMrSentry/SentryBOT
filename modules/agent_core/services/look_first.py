"""\"What is in my hand?\": the robot looks before the language model is asked, as if the model had called the tool.

Left to itself the model often answered without looking. Shown the picture it said "I cannot see that" about a cup in the
hand; from the list the camera model writes it answers right (measured 2026-12-29, ``docs/plan/GORME_PLANI.md``).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .seeing_question import asks_about_the_picture

ASK_TOOL = "ask_vlm_about_scene"
LOOKING_TOOLS = frozenset({ASK_TOOL, "describe_scene", "get_vision", "get_visual_context"})
SEEN_ALREADY = "You have just looked: the list above is all your camera shows now. Answer from it, in your own words."


class LookFirst:
    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        cfg = cfg or {}
        self.enabled = bool(cfg.get("enabled", True))
        self.sure_from = float(cfg.get("sure_from", 0.7))
        self.looked = False  # in the turn that runs now

    def is_wanted(self, words: str, decision: Any) -> bool:
        """By the words themselves, or because the fast decision is sure that the sentence means it."""
        if not self.enabled:
            return False
        meant = getattr(decision, "suggested_tool", None) == ASK_TOOL
        return asks_about_the_picture(words) or (meant and float(decision.module_confidence) >= self.sure_from)

    @staticmethod
    def as_called(words: str, seen: str) -> List[Dict[str, Any]]:
        """The look in the form in which the model calls a tool; so it also stays in the talk for the next question."""
        call = {"function": {"name": ASK_TOOL, "arguments": {"question": words}}}
        return [
            {"role": "assistant", "content": "", "tool_calls": [call]},
            {"role": "tool", "name": ASK_TOOL, "content": seen},
        ]

    @staticmethod
    def without_looking(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """The tools of a turn in which it has looked already."""
        return [tool for tool in tools if tool.get("function", {}).get("name") not in LOOKING_TOOLS]


__all__ = ["ASK_TOOL", "LOOKING_TOOLS", "SEEN_ALREADY", "LookFirst"]
