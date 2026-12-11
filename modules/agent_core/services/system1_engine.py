from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("agent.system1_engine")

THINKING_FILLERS_TR = [
    "Hemen bakıyorum...",
    "Bir düşüneyim...",
    "Hımm, anladım...",
    "Bakalım dostum...",
    "Hemen inceliyorum...",
]

THINKING_FILLERS_EN = [
    "Hmm, let me think...",
    "Looking into that...",
    "One second...",
    "Checking that for you...",
]

FAST_ACK_TR = [
    "Hemen yapıyorum!",
    "Tamamdır!",
    "Anlaşıldı!",
]

FAST_ACK_EN = [
    "On it!",
    "Right away!",
    "Got it!",
]


_DEFAULT_AFFECT_PALETTES: Dict[str, Dict[str, Any]] = {
    "anger": {
        "anim_mild": "slow_breathe",
        "anim_intense": "strobe",
        "mild": ["#8B0000", "#A52A2A", "#B22222"],
        "intense": ["#FF0000", "#FF1E00", "#DC143C"],
        "face": "angry",
        "emotion": "anger",
        "oled_text": ">_<",
        "body_pose": {"pan_delta": -4, "tilt_delta": 6},
    },
    "user_rude": {
        "anim_mild": "slow_breathe",
        "anim_intense": "strobe",
        "mild": ["#ff3333", "#8B0000"],
        "intense": ["#FF0000", "#DC143C"],
        "face": "sad",
        "emotion": "sorrow",
        "oled_text": ":'(",
        "body_pose": {"pan_delta": -3, "tilt_delta": 5},
    },
    "disgust": {
        "anim_mild": "flicker",
        "anim_intense": "flicker",
        "mild": ["#556B2F", "#6B8E23", "#4A5D23"],
        "intense": ["#808000", "#7FFF00", "#2E8B57"],
        "face": "disgusted",
        "emotion": "disgust",
        "oled_text": ":P",
        "body_pose": {"pan_delta": -6, "tilt_delta": -4},
    },
    "joy": {
        "anim_mild": "breathe",
        "anim_intense": "pulse",
        "mild": ["#00FF88", "#20B2AA", "#3CB371"],
        "intense": ["#00FFCC", "#39FF14", "#FFD700"],
        "face": "happy",
        "emotion": "joy",
        "oled_text": "^_^",
        "body_pose": {"pan_delta": 5, "tilt_delta": -3},
    },
    "user_praise": {
        "anim_mild": "breathe",
        "anim_intense": "pulse",
        "mild": ["#00ff88", "#20B2AA"],
        "intense": ["#00FFCC", "#39FF14"],
        "face": "happy",
        "emotion": "joy",
        "oled_text": "^_^",
        "body_pose": {"pan_delta": 5, "tilt_delta": -3},
    },
    "fear": {
        "anim_mild": "slow_fade",
        "anim_intense": "rapid_flash",
        "mild": ["#483D8B", "#4B0082"],
        "intense": ["#FF1493", "#FF0033"],
        "face": "fear",
        "emotion": "fear",
        "oled_text": "O_O",
        "body_pose": {"pan_delta": 0, "tilt_delta": 8},
    },
    "curiosity": {
        "anim_mild": "static",
        "anim_intense": "sweep",
        "mild": ["#4682B4", "#5F9EA0"],
        "intense": ["#00D4FF", "#00FFFF"],
        "face": "curious",
        "emotion": "curiosity",
        "oled_text": "o_O",
        "body_pose": {"pan_delta": 6, "tilt_delta": 2},
    },
    "sadness": {
        "anim_mild": "slow_breathe",
        "anim_intense": "slow_fade",
        "mild": ["#1E3A8A", "#2563EB"],
        "intense": ["#1D4ED8", "#1E40AF"],
        "face": "sad",
        "emotion": "sorrow",
        "oled_text": ":'(",
        "body_pose": {"pan_delta": -3, "tilt_delta": 5},
    },
    "neutral": {
        "anim_mild": "static",
        "anim_intense": "breathe",
        "mild": ["#00D4FF", "#4060FF"],
        "intense": ["#00D4FF", "#4060FF"],
        "face": "neutral",
        "emotion": "neutral",
        "oled_text": "-_-",
        "body_pose": {"pan_delta": 0, "tilt_delta": 0},
    },
}


@dataclass
class System1Decision:
    """Represents a single System 1 reflex decision."""

    target_module: str
    module_confidence: float
    is_direct_command: bool
    direct_confidence: float
    affective_event: str
    affect_confidence: float
    urgency_score: float
    urgency_confidence: float
    inference_ms: float
    suggested_tool: Optional[str] = None
    suggested_action: Optional[Dict[str, Any]] = None
    raw_answers: Dict[str, Any] = field(default_factory=dict)
    emergency_threshold: float = 2.0
    emergency_target_confidence_threshold: float = 0.90
    emergency_direct_confidence_threshold: float = 0.80
    emergency_urgency_confidence_threshold: float = 0.80

    @property
    def is_emergency(self) -> bool:
        direct_is_confident = (
            self.is_direct_command
            and self.direct_confidence >= self.emergency_direct_confidence_threshold
        )
        target_is_confident = (
            self.target_module == "emergency_stop"
            and self.module_confidence >= self.emergency_target_confidence_threshold
        )
        urgency_is_confident = (
            self.urgency_score >= self.emergency_threshold
            and self.urgency_confidence >= self.emergency_urgency_confidence_threshold
        )
        return direct_is_confident and (target_is_confident or urgency_is_confident)


class System1Engine:
    """System 1 Reflex Engine backed by Rules + ONNX E5 Semantic Router.

    Provides sub-50ms intent routing, urgency scoring, affective event
    classification, and fast-path reflex execution without invoking heavy LLMs.
    """

    _instance: Optional["System1Engine"] = None
    _lock = threading.Lock()

    MODULE_TOOL_MAP: Dict[str, str] = {
        "neopixel": "set_lights",
        "arduino_serial": "move_head",
        "emergency_stop": "stop_follow",
        "speak": "speak",
        "camera": "get_vision",
        "display": "generate_display_image",
    }

    _ALIAS_MODULE_MAP: Dict[str, List[str]] = {
        "emergency_stop": ["arduino_serial", "autonomy"],
        "camera": ["vlm_bridge", "camera"],
        "display": ["display", "agent_core"],
        "speak": ["speak"],
        "neopixel": ["neopixel", "interactions"],
        "arduino_serial": ["arduino_serial", "hardware"],
        "system2_chat": ["autonomy", "agent_core"],
    }

    def __init__(
        self,
        enabled: bool = True,
        confidence_threshold: float = 0.60,
        system1_cfg: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.enabled = enabled
        self.confidence_threshold = float(confidence_threshold)

        _cfg = system1_cfg or {}
        rules_cfg = _cfg.get("rules", {}) if isinstance(_cfg.get("rules"), dict) else {}
        self.rules_enabled = bool(rules_cfg.get("enabled", True))
        embed_cfg = _cfg.get("embed", {}) if isinstance(_cfg.get("embed"), dict) else {}
        self.embed_enabled = bool(embed_cfg.get("enabled", True))
        self._embed_cfg = dict(embed_cfg)

        fast_cfg = _cfg.get("fast_path", {}) if isinstance(_cfg.get("fast_path"), dict) else {}
        self.fast_path_enabled = bool(fast_cfg.get("enabled", True))
        self.emergency_bypass_safety = bool(fast_cfg.get("emergency_bypass_safety", False))

        filler_cfg = _cfg.get("filler", {}) if isinstance(_cfg.get("filler"), dict) else {}
        self.filler_enabled = bool(filler_cfg.get("enabled", True))
        self.filler_cooldown_s = float(filler_cfg.get("cooldown_s", 12.0))
        self.filler_mood_aware = bool(filler_cfg.get("mood_aware", True))
        self._last_filler_ts = 0.0

        affect_cfg = _cfg.get("affective", {}) if isinstance(_cfg.get("affective"), dict) else {}
        self.mood_impact_scale = float(affect_cfg.get("mood_impact_scale", 1.0))
        self.vision_events_enabled = bool(affect_cfg.get("vision_events", True))
        self.face_emotion_events_enabled = bool(affect_cfg.get("face_emotion_events", True))
        self.palettes = self._init_palettes(affect_cfg.get("palettes"))
        self._last_palette_colors: Dict[str, str] = {}

        urgency_cfg = _cfg.get("urgency", {}) if isinstance(_cfg.get("urgency"), dict) else {}
        self.emergency_threshold = float(urgency_cfg.get("emergency_threshold", 2.0))
        self.high_urgency_threshold = float(urgency_cfg.get("high_threshold", 1.5))
        self.high_urgency_confidence_threshold = float(urgency_cfg.get("high_confidence_threshold", 0.60))
        self.emergency_target_confidence_threshold = float(
            urgency_cfg.get("emergency_target_confidence_threshold", 0.90)
        )
        self.emergency_direct_confidence_threshold = float(
            urgency_cfg.get("emergency_direct_confidence_threshold", 0.80)
        )
        self.emergency_urgency_confidence_threshold = float(
            urgency_cfg.get("emergency_urgency_confidence_threshold", 0.80)
        )
        self.sensor_boost_hz = float(urgency_cfg.get("sensor_boost_hz", 5.0))
        self.sensor_boost_hold_s = float(urgency_cfg.get("sensor_boost_hold_s", 8.0))

        action_cfg = _cfg.get("action_proposals", {})
        self.action_proposal_cfg = action_cfg if isinstance(action_cfg, dict) else {}

        telem_cfg = _cfg.get("telemetry", {}) if isinstance(_cfg.get("telemetry"), dict) else {}
        self._log_decisions = bool(telem_cfg.get("log_decisions", True))
        self._max_decision_log = int(telem_cfg.get("max_decision_log", 20))

        self._decision_count = 0
        self._total_inference_ms = 0.0
        self._last_decisions: List[Dict[str, Any]] = []
        self._last_decision: Optional["System1Decision"] = None
        self._last_decision_text: str = ""

    @classmethod
    def get_instance(cls, config: Optional[Dict[str, Any]] = None, raw: bool = False) -> "System1Engine":
        """Thread-safe singleton accessor.

        raw=True returns the base System1Engine (used by System1CascadeEngine).
        Otherwise backend='cascade' returns the System1CascadeEngine wrapper.
        """
        cfg_probe = config or {}
        tri_probe = cfg_probe.get("tri_layer", {}) if isinstance(cfg_probe.get("tri_layer"), dict) else {}
        s1_probe = tri_probe.get("system1", {}) if isinstance(tri_probe.get("system1"), dict) else {}
        backend = str(s1_probe.get("backend", "")).strip().lower()
        if not raw and backend == "cascade":
            from modules.agent_core.services.system1_cascade import System1CascadeEngine

            return System1CascadeEngine.get_instance(config)  # type: ignore[return-value]

        with cls._lock:
            if cls._instance is None:
                enabled = bool(s1_probe.get("enabled", True)) and backend != "off"
                threshold = float(s1_probe.get("confidence_threshold", 0.60))
                cls._instance = cls(
                    enabled=enabled,
                    confidence_threshold=threshold,
                    system1_cfg=s1_probe,
                )
            return cls._instance

    @property
    def is_available(self) -> bool:
        return self.enabled

    @property
    def _is_available(self) -> bool:
        return self.enabled

    def _apply_decision_defaults(self, decision: "System1Decision") -> None:
        decision.emergency_threshold = self.emergency_threshold
        decision.emergency_target_confidence_threshold = self.emergency_target_confidence_threshold
        decision.emergency_direct_confidence_threshold = self.emergency_direct_confidence_threshold
        decision.emergency_urgency_confidence_threshold = self.emergency_urgency_confidence_threshold
        if decision.suggested_tool is None:
            decision.suggested_tool = self.MODULE_TOOL_MAP.get(decision.target_module)

    def _record_telemetry(self, cleaned: str, decision: "System1Decision") -> None:
        self._decision_count += 1
        self._total_inference_ms += decision.inference_ms
        self._last_decision = decision
        self._last_decision_text = cleaned
        if self._log_decisions:
            self._last_decisions.append({
                "text": cleaned[:50],
                "target": decision.target_module,
                "conf": round(decision.module_confidence, 3),
                "direct": decision.is_direct_command,
                "affect": decision.affective_event,
                "urgency": round(decision.urgency_score, 2),
                "ms": decision.inference_ms,
                "timestamp": time.time(),
            })
            if len(self._last_decisions) > self._max_decision_log:
                self._last_decisions = self._last_decisions[-self._max_decision_log:]

    def decide(self, text: str) -> Optional["System1Decision"]:
        """Run fast System 1 inference on user input (Rules + ONNX Semantic Router)."""
        if not self.enabled:
            return None
        cleaned = str(text or "").strip()
        if not cleaned:
            return None

        decision: Optional[System1Decision] = None
        if self.rules_enabled:
            from modules.agent_core.services.system1_rules import classify as rules_classify

            decision = rules_classify(cleaned, action_proposal_cfg=self.action_proposal_cfg)
        if decision is None and self.embed_enabled:
            from modules.agent_core.services.system1_embed import System1EmbedEngine

            decision = System1EmbedEngine.get_instance(self._embed_cfg).decide(cleaned)
        if decision is not None:
            self._apply_decision_defaults(decision)
            self._record_telemetry(cleaned, decision)
        return decision

    def route(self, user_prompt: str, available_modules: Sequence[str]) -> List[str]:
        """Return prioritized list of modules based on System 1 classification."""
        decision = self.decide(user_prompt)
        if decision is None or decision.module_confidence < self.confidence_threshold:
            return []

        target = decision.target_module
        if target in available_modules:
            return [target]

        candidates = self._ALIAS_MODULE_MAP.get(target, [])
        return [c for c in candidates if c in available_modules]

    def should_fast_path(
        self,
        user_prompt: str,
        world_state: Optional[Dict[str, Any]] = None,
        visual_context: Optional[str] = None,
    ) -> Tuple[bool, Optional["System1Decision"]]:
        """Determine if the prompt qualifies for instant hardware fast-path execution."""
        if not self.fast_path_enabled:
            return False, None

        decision = self.decide_with_context(
            user_prompt,
            world_state=world_state,
            visual_context=visual_context,
        )
        if decision is None:
            return False, None

        if decision.is_emergency:
            return True, decision

        if decision.urgency_score >= self.high_urgency_threshold:
            if decision.is_direct_command and decision.direct_confidence >= self.confidence_threshold:
                return True, decision

        if decision.is_direct_command and decision.direct_confidence >= self.confidence_threshold:
            if decision.target_module in {"neopixel", "arduino_serial", "speak", "emergency_stop"}:
                return True, decision

        return False, decision

    def decide_with_context(
        self,
        text: str,
        world_state: Optional[Dict[str, Any]] = None,
        visual_context: Optional[str] = None,
    ) -> Optional["System1Decision"]:
        """Context-enriched System 1 decision adjusted by world state."""
        enriched = str(text or "").strip()
        if not enriched:
            return None

        if visual_context:
            scene_hint = str(visual_context)[:100]
            enriched = f"{enriched} [Sahne: {scene_hint}]"

        decision = self.decide(enriched)
        if decision is None:
            return None

        if isinstance(world_state, dict):
            battery = world_state.get("battery_percent", 100)
            try:
                bat_val = float(battery)
            except (TypeError, ValueError):
                bat_val = 100.0
            if bat_val < 15 and decision.urgency_score < self.high_urgency_threshold:
                decision.urgency_score = self.high_urgency_threshold

            if world_state.get("follow_active", False) and decision.target_module == "camera":
                decision.module_confidence = min(1.0, decision.module_confidence + 0.15)

        return decision

    def is_urgent(self, decision: Optional["System1Decision"] = None) -> bool:
        """Check if the latest or given decision indicates high urgency."""
        dec = decision or self._last_decision
        if dec is None:
            return False
        return bool(getattr(dec, "is_emergency", False)) or (
            dec.urgency_score >= self.high_urgency_threshold
            and dec.urgency_confidence >= self.high_urgency_confidence_threshold
        )

    def is_emergency_decision(self, decision: Optional["System1Decision"] = None) -> bool:
        """Check if the latest or given decision is an emergency."""
        dec = decision or self._last_decision
        if dec is None:
            return False
        return bool(getattr(dec, "is_emergency", False))

    def get_instant_filler(self, language: str = "tr") -> str:
        """Return an immediate conversational thinking filler (<100ms backchannel)."""
        if not self.filler_enabled:
            return ""
        now = time.time()
        if now - self._last_filler_ts < self.filler_cooldown_s:
            return ""
        self._last_filler_ts = now
        return self._pick_filler(language)

    def get_filler_with_affect(self, language: str = "tr", mood: str = "neutral") -> str:
        """Mood-aware thinking filler adjusted for current emotion."""
        if not self.filler_enabled:
            return ""
        now = time.time()
        if now - self._last_filler_ts < self.filler_cooldown_s:
            return ""
        self._last_filler_ts = now

        if not self.filler_mood_aware or mood == "neutral":
            return self._pick_filler(language)

        is_en = str(language or "tr").lower().startswith("en")
        if mood in ("joy", "curiosity"):
            pool = (
                ["Oh, interesting!", "Let me check!", "Curious about that..."]
                if is_en
                else ["Hemen bakıyorum!", "Ooo, ilginç bir soru!", "Bakalım ne bulacağım..."]
            )
        elif mood in ("sadness", "tired"):
            pool = (
                ["Let me see...", "Thinking...", "Hmm..."]
                if is_en
                else ["Hmm, bakayım...", "Bir kontrol edeyim...", "Düşünüyorum..."]
            )
        elif mood in ("anger", "furious"):
            pool = (
                ["Fine, checking.", "One moment.", "Looking into it."]
                if is_en
                else ["Tamam, hemen bakıyorum.", "Bir dakika.", "İnceliyorum."]
            )
        elif mood in ("fear",):
            pool = (
                ["O-okay, let me check...", "Hmm, checking..."]
                if is_en
                else ["T-tamam, bakıyorum...", "Hemen kontrol ediyorum..."]
            )
        else:
            pool = THINKING_FILLERS_EN if is_en else THINKING_FILLERS_TR

        return random.choice(pool)

    def _pick_filler(self, language: str = "tr") -> str:
        lang = str(language or "tr").lower()
        if lang.startswith("en"):
            return random.choice(THINKING_FILLERS_EN)
        return random.choice(THINKING_FILLERS_TR)

    def get_fast_ack(self, language: str = "tr") -> str:
        """Return an instant verbal acknowledgment for direct actions."""
        lang = str(language or "tr").lower()
        if lang.startswith("en"):
            return random.choice(FAST_ACK_EN)
        return random.choice(FAST_ACK_TR)

    @staticmethod
    def _init_palettes(cfg_palettes: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        palettes: Dict[str, Dict[str, Any]] = {k: dict(v) for k, v in _DEFAULT_AFFECT_PALETTES.items()}
        if isinstance(cfg_palettes, dict):
            for k, custom in cfg_palettes.items():
                if not isinstance(custom, dict):
                    continue
                k_norm = str(k).strip().lower()
                base = dict(palettes.get(k_norm, _DEFAULT_AFFECT_PALETTES.get("neutral", {})))
                base.update(custom)
                palettes[k_norm] = base
        return palettes

    def get_affective_reaction(self, affect: str, urgency: float = 0.0) -> Dict[str, Any]:
        """Map detected affective event to immediate OLED face, LED color cluster, and pose."""
        normalized = str(affect or "neutral").strip().lower()
        alias_map = {
            "praise": "user_praise",
            "rude": "user_rude",
            "insult": "anger",
            "scared": "fear",
            "curious": "curiosity",
            "sorrow": "sadness",
        }
        key = alias_map.get(normalized, normalized)
        entry = self.palettes.get(key) or self.palettes.get("neutral", _DEFAULT_AFFECT_PALETTES["neutral"])

        is_intense = float(urgency) >= self.high_urgency_threshold
        pool = entry.get("intense" if is_intense else "mild", [])
        if not pool:
            pool = entry.get("mild") or entry.get("intense") or ["#00d4ff"]

        last_color = self._last_palette_colors.get(key)
        candidates = [c for c in pool if c != last_color] if len(pool) > 1 else pool
        chosen_color = random.choice(candidates if candidates else pool)
        self._last_palette_colors[key] = chosen_color

        anim_mode = entry.get("anim_intense" if is_intense else "anim_mild", "pulse" if is_intense else "static")

        return {
            "face": entry.get("face", "neutral"),
            "emotion": entry.get("emotion", "neutral"),
            "oled_text": entry.get("oled_text", "-_-"),
            "led_color": chosen_color,
            "led_mode": anim_mode,
            "body_pose": dict(entry.get("body_pose", {"pan_delta": 0, "tilt_delta": 0})),
        }

    def get_telemetry(self) -> Dict[str, Any]:
        """Return System 1 performance telemetry and decision history."""
        avg_ms = (
            round(self._total_inference_ms / self._decision_count, 2)
            if self._decision_count > 0
            else 0.0
        )
        return {
            "available": self.enabled,
            "enabled": self.enabled,
            "fast_path_enabled": self.fast_path_enabled,
            "filler_enabled": self.filler_enabled,
            "confidence_threshold": self.confidence_threshold,
            "emergency_threshold": self.emergency_threshold,
            "high_urgency_threshold": self.high_urgency_threshold,
            "high_urgency_confidence_threshold": self.high_urgency_confidence_threshold,
            "emergency_target_confidence_threshold": self.emergency_target_confidence_threshold,
            "emergency_direct_confidence_threshold": self.emergency_direct_confidence_threshold,
            "emergency_urgency_confidence_threshold": self.emergency_urgency_confidence_threshold,
            "decision_count": self._decision_count,
            "avg_inference_ms": avg_ms,
            "last_decisions": list(self._last_decisions[-5:]),
            "last_target": self._last_decision.target_module if self._last_decision else None,
            "last_urgency": self._last_decision.urgency_score if self._last_decision else None,
        }

    def get_mood_deltas(self, decision: Optional["System1Decision"] = None) -> Dict[str, float]:
        """Compute mood state deltas from a System 1 decision, scaled by mood_impact_scale."""
        dec = decision or self._last_decision
        if dec is None:
            return {}

        scale = self.mood_impact_scale
        deltas: Dict[str, float] = {}

        affect = str(getattr(dec, "affective_event", "") or "").strip().lower()
        if affect in ("user_praise", "joy"):
            deltas["happiness"] = 25.0 * scale
            deltas["anger"] = -15.0 * scale
        elif affect in ("user_rude", "anger"):
            deltas["anger"] = 30.0 * scale
            deltas["happiness"] = -25.0 * scale
            deltas["fear"] = 10.0 * scale
        elif affect == "disgust":
            deltas["anger"] = 15.0 * scale
            deltas["happiness"] = -15.0 * scale
        elif affect == "fear":
            deltas["fear"] = 25.0 * scale
            deltas["energy"] = -10.0 * scale
        elif affect == "sadness":
            deltas["happiness"] = -20.0 * scale
            deltas["energy"] = -10.0 * scale
        elif affect == "curiosity":
            deltas["curiosity"] = 20.0 * scale

        if bool(getattr(dec, "is_emergency", False)):
            deltas["fear"] = deltas.get("fear", 0.0) + 20.0 * scale
            deltas["energy"] = deltas.get("energy", 0.0) - 10.0 * scale
        elif (
            dec.urgency_score >= self.high_urgency_threshold
            and dec.urgency_confidence >= self.high_urgency_confidence_threshold
        ):
            deltas["curiosity"] = deltas.get("curiosity", 0.0) + 10.0 * scale

        if dec.is_direct_command:
            deltas["stimulation_satisfy"] = 15.0 * scale

        if dec.target_module == "system2_chat":
            deltas["social_satisfy"] = 20.0 * scale

        return deltas


__all__ = [
    "FAST_ACK_EN",
    "FAST_ACK_TR",
    "THINKING_FILLERS_EN",
    "THINKING_FILLERS_TR",
    "System1Decision",
    "System1Engine",
]
