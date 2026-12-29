from __future__ import annotations

import logging
from typing import Any, Dict

from .agent_fast_path import AgentFastPathMixin

logger = logging.getLogger("agent.orchestrator")


class AgentMemorySyncMixin(AgentFastPathMixin):
    """Memory consolidation, world context injection, and dialogue observation for AgentOrchestrator."""

    memory: Any
    memory_consolidator: Any
    world_state: Any
    config: Dict[str, Any]

    def _build_memory_consolidator(self) -> Any:
        try:
            from .memory_consolidator import MemoryConsolidator

            try:
                from modules.cognitive_memory import get_default as _social_default

                social_db = _social_default()
            except Exception:
                social_db = None

            from modules.common.model_roles import resolve_role_model

            consolidator = MemoryConsolidator(
                memory=getattr(self, "memory", None),
                social_db=social_db,
                autonomy_client=getattr(self, "autonomy_client", None),
                llm_client=getattr(self, "ollama_client", None) or getattr(self, "provider_client", None),
            )
            consolidator.llm_model = resolve_role_model(
                getattr(self, "config", None),
                "memory",
                fallback=getattr(self, "model", None),
            )
            memory_cfg = (self.config.get("agent") or {}).get("memory") or {}
            consolidator.quiet_s = float(memory_cfg.get("quiet_s", consolidator.quiet_s))
            consolidator.recall_items = int(memory_cfg.get("recall_items", consolidator.recall_items))
            consolidator.keep_in_mind(
                memory_cfg.get("always") or [], int(memory_cfg.get("always_items", consolidator.always_items))
            )
            consolidator.retry_s = float(memory_cfg.get("retry_s", consolidator.retry_s))
            consolidator.sentences_at_once = max(
                1, int(memory_cfg.get("sentences_at_once", consolidator.sentences_at_once))
            )
            consolidator.answer_tokens = int(memory_cfg.get("answer_tokens", consolidator.answer_tokens))
            consolidator.max_waiting = max(1, int(memory_cfg.get("max_waiting", consolidator.max_waiting)))
            if memory_cfg.get("waiting_path"):
                consolidator.resume(str(memory_cfg["waiting_path"]))
            return consolidator
        except Exception as exc:
            logger.warning("MemoryConsolidator not available: %s", exc)
            return None

    def _shutdown_memory_consolidator(self) -> None:
        consolidator = getattr(self, "memory_consolidator", None)
        if consolidator is not None and hasattr(consolidator, "shutdown"):
            try:
                consolidator.shutdown()
            except Exception as exc:
                logger.debug("MemoryConsolidator shutdown failed: %s", exc)

    def _get_world_memory_context(self, query: str = "") -> str:
        consolidator = getattr(self, "memory_consolidator", None)
        if not consolidator or not hasattr(consolidator, "get_context_summary"):
            return ""
        try:
            return consolidator.get_context_summary(query=query, speaker=self._current_speaker()) or ""
        except Exception as exc:
            logger.debug("get_world_memory_context failed: %s", exc)
            return ""

    def _current_speaker(self) -> str:
        world_state = getattr(self, "world_state", None)
        if world_state and hasattr(world_state, "get_state"):
            try:
                state = world_state.get_state()
                return str(state.get("speaker", "") or "").strip()
            except Exception:
                pass
        return ""
