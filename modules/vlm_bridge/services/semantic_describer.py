from __future__ import annotations
"""Scene semantic description and personalization layer.

Bu katman robotu daha "canlı" hissettirmek için algılanan objeleri,
kişileri ve tehlikeleri doğal dile çevirir. Ollama varsa kullanır;
yoksa kurallı basit bir özet üretir.
"""

import time
import logging
from typing import List, Dict, Any, Optional

logger = logging.getLogger("vlm_bridge.semantic")

try:
    from .llm_client import generate_text
except Exception:
    from modules.vlm_bridge.services.llm_client import generate_text  # type: ignore

class SemanticDescriber:
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.last_llm_call = 0.0
        self.llm_interval_s = 5.0

    def build_prompt(self, objects: List[Dict[str, Any]]) -> str:
        parts = []
        for o in objects:
            lbl = o.get("label") or o.get("name") or "unknown"
            dist = o.get("distance_m")
            name = o.get("name")
            if name and name != "Unknown":
                lbl = name
            if dist:
                parts.append(f"{lbl} ~{dist}m")
            else:
                parts.append(lbl)
        scene_line = ". ".join(parts)
        return (
            "Sen bir arkadaş canlısı robot sensörüsün. Türkçe cevap ver. "
            "Sahneyi 2-3 cümlede anlat: önce genel durum, sonra önemli kişi/nesneler ve mümkünse mesafe bilgisi. "
            "Sıcak ve empatik ol ama tek cümleye düşme. "
            f"Algılanan: {scene_line}."
        )

    def llm_summarize(self, objects: List[Dict[str, Any]]) -> Optional[str]:
        now = time.time()
        if now - self.last_llm_call < self.llm_interval_s:
            return None
        self.last_llm_call = now
        prompt = self.build_prompt(objects)
        from modules.common.model_roles import DEFAULT_VISION_MODEL, resolve_role_model

        ollama_section = self.config.get("ollama", {}) if isinstance(self.config.get("ollama", {}), dict) else {}
        llm_cfg = dict(ollama_section)
        llm_cfg.setdefault("model", resolve_role_model(self.config, "vision", fallback=DEFAULT_VISION_MODEL))
        timeout = float(llm_cfg.get("timeout", 5.0))
        return generate_text(prompt, llm_cfg, timeout=timeout, response_lang="tr")

    def fallback_summary(self, objects: List[Dict[str, Any]]) -> str:
        counts = {}
        for o in objects:
            lbl = o.get("label") or o.get("name") or "unknown"
            counts[lbl] = counts.get(lbl, 0) + 1
        parts = [f"{c} {n}" for n, c in counts.items()]
        return "Etrafımda " + ", ".join(parts) + " görüyorum." if parts else "Etrafta belirgin bir şey yok."

    def describe(self, objects: List[Dict[str, Any]]) -> str:
        return self.llm_summarize(objects) or self.fallback_summary(objects)
