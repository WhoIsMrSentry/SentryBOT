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

    # Feelings settle: (where they come to rest, how long half of the way there takes)
    _REST = {"happiness": (55, 600), "energy": (75, 1200), "curiosity": (45, 300), "fear": (0, 45), "anger": (0, 120)}

    def update(self, company: bool = False) -> None:
        """Called periodically: feelings settle, needs grow. `company`: somebody is in view."""
        with self._lock:
            now = time.time()
            dt = now - self.last_update
            self.last_update = now

            cfg = self.config.get("defaults", {}).get("mood", {})
            baseline, half_life = cfg.get("baseline") or {}, cfg.get("half_life_s") or {}
            passed = max(0.0, dt) * float(cfg.get("decay_rate", 1.0))
            for axis, (rest_at, half_s) in self._REST.items():
                target = float(baseline.get(axis, rest_at))
                left = 0.5 ** (passed / max(1.0, float(half_life.get(axis, half_s))))
                self.state[axis] = target + (self.state[axis] - target) * left
            self._update_needs(dt, company)
            self._maybe_snapshot()

    def _need_rate(self, name: str, key: str, default: float = 0.0) -> float:
        block = self._needs_cfg.get(name, {}) if isinstance(self._needs_cfg.get(name), dict) else {}
        try:
            return float(block.get(key, default))
        except (TypeError, ValueError):
            return default

    def _update_needs(self, dt: float, company: bool) -> None:
        """High social = lonely, high stimulation = bored, high rest = rested. (Caller holds lock.)"""
        lonelier = self._need_rate("social", "growth_in_company_per_s" if company else "growth_per_s", 0.03)
        bored = self._need_rate("stimulation", "growth_per_s", 0.04)
        rested = -self._need_rate("rest", "drain_per_s", 0.01)
        if not company:
            rested = self._need_rate("rest", "recover_per_s", rested)
        for need, per_s in (("social", lonelier), ("stimulation", bored), ("rest", rested)):
            self.state[need] = max(0, min(100, self.state[need] + per_s * dt))

    def talked_with_somebody(self) -> None:
        """Somebody said something to the robot: less lonely, less bored."""
        for need in ("social", "stimulation"):
            self.satisfy_need(need, self._need_rate(need, "talk_relief", 20.0))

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
                self.satisfy_need("social", 20)
            elif event == "user_rude":
                self.modify("anger", 30)
                self.modify("happiness", -25)
                self.modify("fear", 10)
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
