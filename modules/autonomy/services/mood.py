import copy
import threading
import time
import logging
from typing import Any, Optional

logger = logging.getLogger("autonomy.mood")

class MoodManager:
    """Mood/needs state with thread-safe access.

    Written concurrently from the brain loop, STT-final HTTP threads and the
    agentic worker pool (C1): every mutation and read runs under one RLock;
    ``snapshot()`` hands out a deep copy instead of the live dict.
    """

    def __init__(self, config, social_db: Optional[Any] = None):
        self._lock = threading.RLock()
        self.config = config
        defaults = config.get("defaults", {}).get("mood", {})

        needs_cfg = defaults.get("needs", {}) if isinstance(defaults.get("needs"), dict) else {}
        self._needs_cfg = needs_cfg
        self.state = {
            "happiness": defaults.get("initial_happiness", 50),
            "energy": defaults.get("initial_energy", 100),
            "curiosity": 50,
            "fear": 0,
            "anger": 0,
            "social": float((needs_cfg.get("social") or {}).get("initial", 50)),
            "stimulation": float((needs_cfg.get("stimulation") or {}).get("initial", 40)),
            "rest": float((needs_cfg.get("rest") or {}).get("initial", 80)),
        }

        self.last_update = time.time()
        if social_db is None:
            try:
                from modules.cognitive_memory import get_default as _social_default  # type: ignore

                social_db = _social_default()
            except Exception:
                social_db = None
        self._social_db = social_db
        self._last_snapshot_ts = 0.0
        self._snapshot_interval_s = float(defaults.get("snapshot_interval_s", 30.0))

    def _maybe_snapshot(self) -> None:
        if self._social_db is None:
            return
        now = time.time()
        if now - self._last_snapshot_ts < self._snapshot_interval_s:
            return
        try:
            self._social_db.mood_snapshots.record(
                happiness=float(self.state.get("happiness", 0) or 0),
                energy=float(self.state.get("energy", 0) or 0),
                curiosity=float(self.state.get("curiosity", 0) or 0),
                fear=float(self.state.get("fear", 0) or 0),
                dominant=self.get_dominant_emotion(),
                ts=now,
            )
            self._last_snapshot_ts = now
        except Exception:
            pass
        
    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.state)

    def update(self):
        """Called periodically to decay/update moods"""
        with self._lock:
            now = time.time()
            dt = now - self.last_update
            self.last_update = now

            decay = self.config.get("defaults", {}).get("mood", {}).get("decay_rate", 0.1) * dt

            # Natural decay/recovery
            self.state["happiness"] = max(0, self.state["happiness"] - (decay * 0.5))
            self.state["energy"] = max(0, self.state["energy"] - (decay * 0.2))
            self.state["curiosity"] = min(100, self.state["curiosity"] + (decay * 0.5)) # Curiosity grows when idle
            self.state["fear"] = max(0, self.state["fear"] - (decay * 2.0)) # Fear recovers quickly
            self.state["anger"] = max(0, self.state["anger"] - (decay * 1.5)) # Anger cools down over time
            self._update_needs(dt)
            self._maybe_snapshot()

    def _need_rate(self, name: str, key: str, default: float = 0.0) -> float:
        block = self._needs_cfg.get(name, {}) if isinstance(self._needs_cfg.get(name), dict) else {}
        try:
            return float(block.get(key, default))
        except (TypeError, ValueError):
            return default

    def _update_needs(self, dt: float) -> None:
        """Config-driven social / stimulation / rest need axes. (Caller holds lock.)"""
        social_decay = self._need_rate("social", "decay_per_s", 0.08)
        stim_growth = self._need_rate("stimulation", "growth_per_s", 0.12)
        rest_drain = self._need_rate("rest", "drain_per_s", 0.06)
        self.state["social"] = max(0, min(100, self.state["social"] - social_decay * dt))
        self.state["stimulation"] = max(0, min(100, self.state["stimulation"] + stim_growth * dt))
        self.state["rest"] = max(0, min(100, self.state["rest"] - rest_drain * dt))

    def satisfy_need(self, need: str, amount: float) -> None:
        key = str(need or "").strip().lower()
        if key not in {"social", "stimulation", "rest"}:
            return
        delta = float(amount)
        with self._lock:
            if key == "rest":
                self.state[key] = max(0, min(100, self.state[key] + delta))
            else:
                self.state[key] = max(0, min(100, self.state[key] - delta))

    def get_needs(self) -> dict:
        with self._lock:
            return {
                "social": round(float(self.state.get("social", 0)), 1),
                "stimulation": round(float(self.state.get("stimulation", 0)), 1),
                "rest": round(float(self.state.get("rest", 0)), 1),
            }

    def get_risk_and_safety(self) -> dict[str, float]:
        """Return canonical 0..1 risk (high=danger) and safety_level (high=safe) derived from fear."""
        with self._lock:
            fear = max(0.0, min(100.0, float(self.state.get("fear", 0.0) or 0.0)))
        risk = round(fear / 100.0, 3)
        return {
            "risk": risk,
            "safety_level": round(max(0.0, 1.0 - risk), 3),
            "fear": round(fear, 1),
        }

    def modify(self, mood, delta):
        with self._lock:
            if mood in self.state:
                self.state[mood] = max(0, min(100, self.state[mood] + delta))
                self._maybe_snapshot()

    def apply_affective_event(self, event_name: str) -> str:
        """Apply a System 1 affective event directly to internal mood state."""
        event = str(event_name or "").strip().lower()
        with self._lock:
            if event == "user_praise":
                self.modify("happiness", 25)
                self.modify("anger", -15)
                self.modify("social", 20)
            elif event == "user_rude":
                self.modify("anger", 30)
                self.modify("happiness", -25)
                self.modify("fear", 10)
        return self.get_dominant_emotion()

    def apply_system1_decision(self, decision) -> str:
        """Apply a full System1Decision object to mood state.

        Processes affective event, urgency impact, direct command stimulation,
        and social chat satisfaction in one atomic operation.

        Args:
            decision: System1Decision instance from system1_engine.py
        Returns:
            Dominant emotion string after update
        """
        with self._lock:
            # 1. Affective event
            affect = getattr(decision, "affective_event", "neutral")
            if affect and affect != "neutral":
                self.apply_affective_event(affect)

            # 2. Urgency → fear/energy impact
            urgency = float(getattr(decision, "urgency_score", 0.0))
            if urgency >= 2.0:
                self.modify("fear", min(40, urgency * 15))
                self.modify("energy", -10)
            elif urgency >= 1.0:
                self.modify("curiosity", 10)

            # 3. Direct command → stimulation satisfaction
            if getattr(decision, "is_direct_command", False):
                self.satisfy_need("stimulation", 15)

            # 4. Conversational target → social satisfaction
            target = getattr(decision, "target_module", "")
            if target == "system2_chat":
                self.satisfy_need("social", 20)

            self._maybe_snapshot()

        return self.get_dominant_emotion()
            
    def get_dominant_emotion(self):
        # Determine the dominant emotion for LEDs / eyes / body language.
        # Order encodes priority: high-arousal negative states win first.
        with self._lock:
            mood_cfg = self.config.get("defaults", {}).get("mood", {}) if isinstance(self.config.get("defaults"), dict) else {}
            anger_thresh = float(mood_cfg.get("anger_threshold", 45))
            furious_thresh = float(mood_cfg.get("furious_threshold", 75))
            anger = self.state.get("anger", 0)
            fear = self.state["fear"]
            happiness = self.state["happiness"]
            curiosity = self.state["curiosity"]
            energy = self.state["energy"]
        if anger > furious_thresh:
            return "furious"
        if fear > 50:
            return "fear"
        if anger > anger_thresh:
            return "anger"
        if happiness > 70:
            return "joy"
        if happiness < 30:
            return "sadness"
        if curiosity > 80:
            return "curiosity"
        if energy < 20:
            return "tired"
        return "neutral"

    def get_body_language_profile(self):
        emotion = self.get_dominant_emotion()
        profiles = (
            self.config.get("defaults", {})
            .get("body_language", {})
            .get("profiles", {})
        )
        profile = profiles.get(emotion) if isinstance(profiles, dict) else None
        if isinstance(profile, dict):
            return profile
        fallback = {
            "joy": {"pan_delta": 6, "tilt_delta": 4, "event": "autonomy.joy"},
            "curiosity": {"pan_delta": 8, "tilt_delta": 3, "event": "autonomy.curious"},
            "fear": {"pan_delta": 10, "tilt_delta": 6, "event": "autonomy.alert"},
            "anger": {"pan_delta": 9, "tilt_delta": 5, "event": "autonomy.angry"},
            "furious": {"pan_delta": 12, "tilt_delta": 7, "event": "autonomy.angry"},
            "tired": {"pan_delta": 2, "tilt_delta": 2, "event": "autonomy.tired"},
            "sadness": {"pan_delta": 3, "tilt_delta": 5, "event": "autonomy.sad"},
            "neutral": {"pan_delta": 4, "tilt_delta": 3, "event": "autonomy.neutral"},
        }
        return fallback.get(emotion, fallback["neutral"])

    def get_speech_tone(self) -> dict:
        """Returns rate, pitch, and speed adjustments based on current emotion."""
        emotion = self.get_dominant_emotion()
        if emotion in ["joy", "curiosity"]:
            return {"speed": 1.15, "pitch": 1.1, "emotion": emotion}
        elif emotion in ["sadness", "tired"]:
            return {"speed": 0.85, "pitch": 0.9, "emotion": emotion}
        elif emotion in ["fear", "anger", "furious"]:
            return {"speed": 1.25, "pitch": 1.2, "emotion": emotion}
        return {"speed": 1.0, "pitch": 1.0, "emotion": "neutral"}

    def __getitem__(self, key):
        with self._lock:
            return self.state.get(key)
