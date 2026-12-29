"""Gives a memory the sentence model that the fast decision uses too, so that it is loaded only once."""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("cognitive_memory.embedding_hook")


def hook_embedding_provider(rag: Any, name: str = "rag") -> None:
    if getattr(rag, "_embedding_hooked", False):
        return
    try:
        from modules.agent_core.services.system1_embed import System1EmbedEngine

        engine = System1EmbedEngine.get_instance()
        if not engine.enabled or not engine.model.is_there:
            logger.debug("%s is searched by words only: no sentence model", name)
            return
        rag.set_embedding_provider(engine.embed_vector)
        rag._embedding_hooked = True
        rag._vectors.made_by(engine.model.name)
        logger.debug("%s is searched by meaning", name)
    except Exception as exc:
        logger.warning("%s is searched by words only: %s", name, exc)


__all__ = ["hook_embedding_provider"]
