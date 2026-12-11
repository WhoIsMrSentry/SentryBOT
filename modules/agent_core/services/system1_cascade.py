from __future__ import annotations

from collections import OrderedDict
import copy
import logging
import threading
from typing import Any, Dict, Optional, Sequence, Tuple

from modules.agent_core.services.system1_rules import classify as rules_classify

logger = logging.getLogger("agent.system1_cascade")


class System1CascadeEngine:
    """Tiered System 1 engine: rules (<1ms) -> ONNX E5 embedding (~50ms).

    Exposes the exact System1Engine public contract so any consumer can receive
    this instance transparently and benefit from sub-millisecond rule hits and caching.
    """

    _instance: Optional["System1CascadeEngine"] = None
    _lock = threading.Lock()

    MODULE_TOOL_MAP: Dict[str, str] = {
        "neopixel": "set_lights",
        "arduino_serial": "move_head",
        "emergency_stop": "stop_follow",
        "speak": "speak",
        "camera": "get_vision",
        "display": "generate_display_image",
    }

    def __init__(self, system1_engine: Any, s1_cfg: Dict[str, Any]) -> None:
        self._engine = system1_engine
        self.enabled = bool(s1_cfg.get("enabled", True))
        rules_cfg = s1_cfg.get("rules", {}) if isinstance(s1_cfg.get("rules"), dict) else {}
        self.rules_enabled = bool(rules_cfg.get("enabled", True))
        embed_cfg = s1_cfg.get("embed", {}) if isinstance(s1_cfg.get("embed"), dict) else {}
        self._embed = None
        self._embed_enabled = bool(embed_cfg.get("enabled", True))
        self._embed_cfg = embed_cfg
        self._tier_counts: Dict[str, int] = {"rules": 0, "embed": 0, "none": 0}
        self._last_backend = "none"
        cache_cfg = s1_cfg.get("cache", {}) if isinstance(s1_cfg.get("cache"), dict) else {}
        self._cache_maxsize = max(0, int(cache_cfg.get("max_entries", 128)))
        self._cache_lock = threading.Lock()
        self._intent_cache: "OrderedDict[str, Optional[Any]]" = OrderedDict()
        self._emotion_cache: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._cache_hits = 0
        self._cache_misses = 0

    def _cache_get_decision(self, key: str) -> Tuple[bool, Optional[Any]]:
        if self._cache_maxsize <= 0:
            return False, None
        with self._cache_lock:
            if key not in self._intent_cache:
                return False, None
            self._intent_cache.move_to_end(key)
            self._cache_hits += 1
            cached = self._intent_cache[key]
            return True, copy.copy(cached) if cached is not None else None

    def _cache_put_decision(self, key: str, decision: Optional[Any]) -> None:
        if self._cache_maxsize <= 0:
            return
        with self._cache_lock:
            self._cache_misses += 1
            self._intent_cache[key] = copy.copy(decision) if decision is not None else None
            self._intent_cache.move_to_end(key)
            while len(self._intent_cache) > self._cache_maxsize:
                self._intent_cache.popitem(last=False)

    def invalidate_cache(self) -> None:
        with self._cache_lock:
            self._intent_cache.clear()
            self._emotion_cache.clear()

    def cache_stats(self) -> Dict[str, Any]:
        with self._cache_lock:
            total = self._cache_hits + self._cache_misses
            return {
                "intent_entries": len(self._intent_cache),
                "emotion_entries": len(self._emotion_cache),
                "max_entries": self._cache_maxsize,
                "hits": self._cache_hits,
                "misses": self._cache_misses,
                "hit_rate": round(self._cache_hits / total, 4) if total else 0.0,
            }

    @classmethod
    def get_instance(cls, config: Optional[Dict[str, Any]] = None) -> "System1CascadeEngine":
        with cls._lock:
            if cls._instance is None:

                tri = (config or {}).get("tri_layer", {})
                if not isinstance(tri, dict):
                    tri = {}
                s1_cfg = tri.get("system1", {})
                if not isinstance(s1_cfg, dict):
                    s1_cfg = {}
                engine = System1CascadeEngine._fresh_engine(config)
                cls._instance = cls(engine, s1_cfg)
            return cls._instance

    @staticmethod
    def _fresh_engine(config: Optional[Dict[str, Any]]) -> Any:
        from modules.agent_core.services import system1_engine as s1_mod

        return s1_mod.System1Engine.get_instance(config, raw=True)

    @property
    def confidence_threshold(self) -> float:
        return self._engine.confidence_threshold

    @property
    def is_available(self) -> bool:
        return True

    @property
    def _is_available(self) -> bool:
        return self.is_available

    @property
    def _last_decision(self) -> Optional[Any]:
        return self._engine._last_decision

    @property
    def high_urgency_threshold(self) -> float:
        return self._engine.high_urgency_threshold

    @property
    def sensor_boost_hz(self) -> float:
        return self._engine.sensor_boost_hz

    @property
    def sensor_boost_hold_s(self) -> float:
        return self._engine.sensor_boost_hold_s

    @property
    def emergency_threshold(self) -> float:
        return self._engine.emergency_threshold

    @property
    def action_proposal_cfg(self) -> Dict[str, Any]:
        return self._engine.action_proposal_cfg

    @property
    def palettes(self) -> Dict[str, Dict[str, Any]]:
        return self._engine.palettes

    @property
    def fast_path_enabled(self) -> bool:
        return self._engine.fast_path_enabled

    @property
    def engine(self) -> Any:
        return self._engine

    @property
    def embed(self) -> Any:
        if self._embed is None and self._embed_enabled:
            from modules.agent_core.services.system1_embed import System1EmbedEngine

            self._embed = System1EmbedEngine.get_instance(self._embed_cfg)
        return self._embed

    def decide(self, text: str) -> Optional[Any]:
        cleaned = str(text or "").strip()
        if not cleaned:
            return None

        cache_key = f"{int(self.rules_enabled)}:{int(self._embed_enabled)}:{cleaned.lower()}"
        hit, cached_decision = self._cache_get_decision(cache_key)
        if hit:
            return cached_decision

        if self.rules_enabled:
            decision = rules_classify(cleaned, action_proposal_cfg=self._engine.action_proposal_cfg)
            if decision is not None:
                if decision.suggested_tool is None:
                    decision.suggested_tool = self.MODULE_TOOL_MAP.get(decision.target_module)
                if decision.is_direct_command and isinstance(decision.raw_answers, dict) and "action_hint" not in decision.raw_answers:
                    from modules.agent_core.services.system1_embed import extract_action_slots
                    hint = extract_action_slots(cleaned, decision.target_module)
                    if hint:
                        decision.raw_answers["action_hint"] = dict(hint)
                self._last_decision_text = cleaned
                self._engine._last_decision_text = cleaned
                self._engine._record_telemetry(cleaned, decision)
                self._record("rules")
                self._cache_put_decision(cache_key, decision)
                return decision

        embed_engine = self.embed if self._embed_enabled else None
        if embed_engine is not None and embed_engine.is_available:
            decision = embed_engine.decide(cleaned)
            if decision is not None:
                if decision.suggested_tool is None:
                    decision.suggested_tool = self.MODULE_TOOL_MAP.get(decision.target_module)
                self._last_decision_text = cleaned
                self._engine._last_decision_text = cleaned
                self._engine._record_telemetry(cleaned, decision)
                self._record("embed")
                self._cache_put_decision(cache_key, decision)
                return decision

        self._record("none")
        self._cache_put_decision(cache_key, None)
        return None

    def decide_with_context(
        self,
        text: str,
        world_state: Optional[Dict[str, Any]] = None,
        visual_context: Optional[str] = None,
    ) -> Optional[Any]:
        enriched = str(text or "").strip()
        if not enriched:
            return None
        if visual_context:
            scene_hint = str(visual_context)[:100]
            enriched = f"{enriched} [Sahne: {scene_hint}]"

        decision = self.decide(enriched)
        if decision is None:
            return None

        if not isinstance(world_state, dict):
            return decision

        battery = world_state.get("battery_percent", 100)
        try:
            bat_val = float(battery)
        except (TypeError, ValueError):
            bat_val = 100.0
        if bat_val < 15 and decision.urgency_score < self._engine.high_urgency_threshold:
            decision.urgency_score = self._engine.high_urgency_threshold

        follow_active = bool(world_state.get("follow_active", False))
        if follow_active and decision.target_module == "camera":
            decision.module_confidence = min(1.0, decision.module_confidence + 0.15)

        return decision

    def should_fast_path(
        self,
        user_prompt: str,
        world_state: Optional[Dict[str, Any]] = None,
        visual_context: Optional[str] = None,
    ) -> Tuple[bool, Optional[Any]]:
        if not self._engine.fast_path_enabled:
            return False, None

        decision = self.decide_with_context(
            user_prompt, world_state=world_state, visual_context=visual_context
        )
        if decision is None:
            return False, None

        if decision.is_emergency:
            return True, decision

        if decision.urgency_score >= self._engine.high_urgency_threshold:
            if decision.is_direct_command and decision.direct_confidence >= self._engine.confidence_threshold:
                return True, decision

        if decision.is_direct_command and decision.direct_confidence >= self._engine.confidence_threshold:
            if decision.target_module in {"neopixel", "arduino_serial", "speak", "emergency_stop"}:
                return True, decision

        return False, decision

    def route(self, user_prompt: str, available_modules: Sequence[str]) -> list[str]:
        decision = self.decide(user_prompt)
        if decision is None:
            return []
        backend = (getattr(decision, "raw_answers", None) or {}).get("backend")
        min_conf = (
            self.embed.threshold_module
            if backend == "embed" and self._embed is not None
            else self._engine.confidence_threshold
        )
        if decision.module_confidence < min_conf:
            return []
        target = decision.target_module
        if target in available_modules:
            return [target]
        alias_map = {
            "emergency_stop": ["arduino_serial", "autonomy"],
            "camera": ["vlm_bridge", "camera"],
            "display": ["display", "agent_core"],
            "speak": ["speak"],
            "neopixel": ["neopixel", "interactions"],
            "arduino_serial": ["arduino_serial", "hardware"],
            "system2_chat": ["autonomy", "agent_core"],
        }
        candidates = alias_map.get(target, [])
        return [c for c in candidates if c in available_modules]

    def is_urgent(self, decision: Optional[Any] = None) -> bool:
        dec = decision or self._current_last_decision()
        if dec is None:
            return False
        return bool(getattr(dec, "is_emergency", False)) or (
            dec.urgency_score >= self._engine.high_urgency_threshold
            and dec.urgency_confidence >= self._engine.high_urgency_confidence_threshold
        )

    def is_emergency_decision(self, decision: Optional[Any] = None) -> bool:
        dec = decision or self._current_last_decision()
        if dec is None:
            return False
        return bool(getattr(dec, "is_emergency", False))

    def get_instant_filler(self, language: str = "tr") -> str:
        return self._engine.get_instant_filler(language)

    def get_filler_with_affect(self, language: str = "tr", mood: str = "neutral") -> str:
        return self._engine.get_filler_with_affect(language, mood)

    def get_fast_ack(self, language: str = "tr") -> str:
        return self._engine.get_fast_ack(language)

    def get_affective_reaction(self, affect: str, urgency: float = 0.0) -> Dict[str, Any]:
        key = f"{str(affect or '').strip().lower()}:{round(float(urgency or 0.0), 1)}"
        with self._cache_lock:
            cached = self._emotion_cache.get(key)
            if cached is not None:
                self._emotion_cache.move_to_end(key)
                self._cache_hits += 1
                return dict(cached)
        reaction = self._engine.get_affective_reaction(affect, urgency)
        if self._cache_maxsize > 0 and isinstance(reaction, dict):
            with self._cache_lock:
                self._emotion_cache[key] = dict(reaction)
                self._emotion_cache.move_to_end(key)
                while len(self._emotion_cache) > self._cache_maxsize:
                    self._emotion_cache.popitem(last=False)
        return reaction

    def get_mood_deltas(self, decision: Optional[Any] = None) -> Dict[str, float]:
        return self._engine.get_mood_deltas(decision or self._current_last_decision())

    def _current_last_decision(self) -> Optional[Any]:
        return self._engine._last_decision

    def _record(self, backend: str) -> None:
        self._last_backend = backend
        self._tier_counts[backend] = self._tier_counts.get(backend, 0) + 1

    def get_telemetry(self) -> Dict[str, Any]:
        s1_stats = self._engine.get_telemetry()
        embed_stats = self.embed.get_telemetry() if self._embed_enabled else {"enabled": False}
        s1_stats["cascade_backend"] = "cascade"
        s1_stats["last_backend"] = self._last_backend
        s1_stats["tier_counts"] = dict(self._tier_counts)
        s1_stats["embed_backend"] = embed_stats
        s1_stats["cache"] = self.cache_stats()
        return s1_stats


__all__ = ["System1CascadeEngine"]
