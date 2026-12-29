from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from modules.common.lang_names import get_language_name
from modules.common.model_roles import ROLE_CODER, explicit_single_model_mode, infer_prompt_role

from .agent_history import earlier_words, for_the_model
from .agent_translation import AgentTranslationMixin
from .introductions import asks_to_be_saved, asks_who_they_are, gives_the_name, who_is_asking
from .tool_picker import sounds_like_a_search
from .written_calls import feeling_rule

logger = logging.getLogger("agent.orchestrator")

# Without it the model sometimes says "I do not see it" right away, above all after a search that found nothing.
_KEEP_THEM = (
    "[WHAT THEY MEAN] They want you to keep a person in mind. Call remember_person with the name they said, and only then "
    "say that you remember. If no name was said, ask for it."
)
_LOOK_FIRST = (
    "[NOT LOOKED YET] If the user is looking for a thing (not a room or a person), call find_object now. "
    "Until then you do not know whether you see it."
)


def _language_label(lang: str) -> str:
    return get_language_name(lang) or f"the language with ISO code '{lang}'"


class AgentFastPathMixin(AgentTranslationMixin):
    """Fast-path dispatching, language directives, and prompt assembly for AgentOrchestrator."""

    config: Dict[str, Any]
    fast_path_enabled: bool
    fast_path_max_chars: int
    persona_system_prompt: str
    chat_history: List[Dict[str, Any]]
    progress_manager: Any
    world_state: Any
    _get_history_snapshot: Callable[[], List[Dict[str, Any]]]
    _current_speaker: Callable[[], str]
    _last_system1_fast_path_decision: Any

    @staticmethod
    def _normalize_session_language(language: Optional[str]) -> str:
        lang = str(language or "tr").strip().lower()
        return lang if lang in {"tr", "en", "de", "es", "fr"} else "tr"

    @staticmethod
    def _language_directive(lang: str, answer_lang: str = "") -> str:
        """`answer_lang` differs from `lang` when the persona always speaks a language of its own."""
        answer = answer_lang or lang
        spoken = f"The user is speaking {_language_label(lang)} (ISO code: {lang})."
        if answer == lang:
            return f"{spoken} Reply ONLY in that language. Do not mix in other languages."
        return f"{spoken} You understand it, but you yourself speak ONLY {_language_label(answer)}: answer, never translate."

    def _build_progress_callback(self, progress_token: str, progress_cb: Optional[Callable] = None) -> Callable:
        def _unified_progress_cb(event: Dict[str, Any]) -> None:
            event["token"] = progress_token
            if hasattr(self, "progress_manager") and self.progress_manager:
                self.progress_manager.on_progress_event(event)
            if progress_cb:
                try:
                    progress_cb(event)
                except Exception:
                    pass
        return _unified_progress_cb

    def _should_fast_path(self, user_prompt: str, *, native_tools: bool = False) -> bool:
        self._last_system1_fast_path_decision = None
        if native_tools:
            return True
        if not getattr(self, "fast_path_enabled", False):
            return False

        # System 1 fast-path check (skip for background/autonomous ack-suppressed turns)
        ack_suppressed = bool(hasattr(self, "_is_ack_suppressed") and self._is_ack_suppressed())
        system1_engine = getattr(self, "system1_engine", None)
        if not ack_suppressed and system1_engine is not None and getattr(system1_engine, "enabled", True):
            try:
                world_state = (
                    self.world_state.get_state()
                    if hasattr(self, "world_state") and hasattr(self.world_state, "get_state")
                    else None
                )
                try:
                    is_fast, decision = system1_engine.should_fast_path(
                        user_prompt,
                        world_state=world_state,
                    )
                except TypeError:
                    # Keep compatibility with injected pre-context System 1 adapters.
                    is_fast, decision = system1_engine.should_fast_path(user_prompt)
                self._last_system1_fast_path_decision = decision
                if is_fast:
                    return True
                if decision is not None and not decision.is_direct_command:
                    return False
            except Exception:
                pass

        max_chars = getattr(self, "fast_path_max_chars", 180)
        return len(str(user_prompt or "").strip()) <= max_chars

    def _stable_system_prompt(self, session_language: str, event_type: Optional[str] = None) -> str:
        """Who the robot is and how it answers. Same text for every question, so Ollama reads it only once."""
        from modules.common.system_prompts import persona_prompt_with_language

        bridge_active = self._bridge_translation_active(session_language, event_type=event_type)
        if not bridge_active:
            lang_rule = self._language_directive(session_language, self._effective_response_language(session_language))
        else:
            lang_rule = (
                f"{self._language_directive('en')} Input has been translated to English for stronger reasoning; "
                "always formulate tool calls and replies in natural English."
            )
        answer = getattr(self, "spoken_answer", None)
        rules = [lang_rule, feeling_rule(), answer.rule() if answer is not None else ""]
        return persona_prompt_with_language(self.persona_system_prompt, "\n\n".join(rule for rule in rules if rule))

    def _turn_notes(self, last_user: str, world_context: str, survival_override: Optional[str]) -> str:
        """Everything that is only true for this question: status, memories, lore, hints."""
        get_lore = getattr(self, "_get_persona_lore_context", None)
        lore = str(get_lore(last_user) or "") if callable(get_lore) and last_user else ""
        notes = [lore, survival_override, world_context]
        raw_answers = getattr(getattr(self, "_last_system1_fast_path_decision", None), "raw_answers", None)
        action_hint = raw_answers.get("action_hint") if isinstance(raw_answers, dict) else None
        if isinstance(action_hint, dict) and action_hint:
            notes.append(f"[SYSTEM1 SEMANTIC HINT] Implied parameters for this indirect request: {action_hint}")
        if sounds_like_a_search(last_user):
            notes.append(_LOOK_FIRST)
        before = getattr(getattr(self, "tool_registry", None), "heard_before", "")
        if gives_the_name(last_user, before):
            notes.append(f"[WHAT THEY MEAN] {before}. My name is {last_user}.")
        elif asks_to_be_saved(last_user):
            notes.append(_KEEP_THEM)
        if asks_who_they_are(last_user):
            scene = self.world_state.current_environment()
            strangers = ["Unknown"] * int(scene.get("strangers", 0))
            notes.append(who_is_asking(self._current_speaker(), [*scene.get("people_present", []), *strangers]))
        if (
            explicit_single_model_mode(getattr(self, "config", None)) is False
            and infer_prompt_role(last_user) == ROLE_CODER
        ):
            notes.append(
                "[CODING TASK] Focus on clean, accurate code and concise technical explanation. "
                "Only invoke robot hardware/motion/light tools if explicitly asked."
            )
        return "\n\n".join(str(note).strip() for note in notes if note and str(note).strip())

    def _native_loop_messages(
        self,
        session_language: str,
        world_context: str = "",
        survival_override: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        event_type = getattr(self, "_active_event_type", None)
        history = self._get_history_snapshot()
        if self._bridge_translation_active(session_language, event_type=event_type):
            history = self._translate_history_for_llm(history, session_language, event_type=event_type)
        rules = self._stable_system_prompt(session_language, event_type) + earlier_words(history)
        messages = [{"role": "system", "content": rules}, *for_the_model(history)]
        later = str(history[-1].get("later") or "") if history else ""
        last = messages[-1]
        if last["role"] == "user":
            words = str(last.get("content") or "").removeprefix(f"[{later}]\n")
            notes = self._turn_notes(words, world_context, survival_override)
            if notes:
                title = ", ".join(filter(None, ("WHAT HAPPENED" if event_type else "THE USER SAYS", later)))
                last["content"] = f"[YOUR STATUS, not said by the user]\n{notes}\n\n[{title}]\n{words}"
        return messages
