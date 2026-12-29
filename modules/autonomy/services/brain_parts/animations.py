"""Head animation helpers for AutonomyBrain."""
from __future__ import annotations

import random
import time
from typing import Any, Tuple

from ..brain_lanes import offload


def head_pose(brain: Any) -> Tuple[int, int]:
    """Where the head points now. The gaze and the animations turn it without telling the brain."""
    arbiter = getattr(brain.client, "head_arbiter", None)
    if arbiter is not None:
        at = arbiter.current_position
        brain.state["current_pan"], brain.state["current_tilt"] = round(at["pan"]), round(at["tilt"])
    return int(brain.state.get("current_pan", 90)), int(brain.state.get("current_tilt", 90))


class AnimationSupportMixin:
    """Provides reusable micro-movements and animation fallbacks."""

    def _perform_micro_movement(self) -> None:
        """Subtle servo movements to simulate breathing/aliveness."""
        if getattr(self, "_agentic_decision_in_progress", False):
            return
        composer = getattr(self, "behavior_composer", None)
        if composer is not None and hasattr(composer, "is_pose_locked") and composer.is_pose_locked():
            return
        # If firmware-level liveliness scheduler is enabled, it handles micro-movements natively
        sched = getattr(self, "liveliness", None)
        if sched is not None and getattr(sched, "enabled", False):
            # Only perform eye/ear micro-gestures in software; let firmware handle servos
            if random.random() < 0.25:
                self._perform_eye_saccade()
            if random.random() < 0.2:
                self._perform_ear_micromovement()
            return

        now = time.time()
        last_micro = float(self.state.get("last_micro_movement_ts", 0.0) or 0.0)
        if now - last_micro < 6.0:
            return
        self.state["last_micro_movement_ts"] = now

        profile = {}
        if hasattr(self, "mood") and hasattr(self.mood, "get_body_language_profile"):
            profile = self.mood.get_body_language_profile() or {}
        pan_delta = max(1, int(profile.get("pan_delta", 4)))
        tilt_delta = max(1, int(profile.get("tilt_delta", 3)))

        center_pan, center_tilt = head_pose(self)
        target_pan = max(45, min(135, center_pan + random.randint(-pan_delta, pan_delta)))
        target_tilt = max(65, min(125, center_tilt + random.randint(-tilt_delta, tilt_delta)))

        self.state["current_pan"] = target_pan
        self.state["current_tilt"] = target_tilt
        try:
            self.client.move_head(target_pan, target_tilt)
        except Exception:
            pass

        evt = profile.get("event")
        if isinstance(evt, str) and evt and random.random() < 0.18:
            self.client.push_interaction_event(evt)

        # Layer subtle eye + ear life on top of head motion for richer liveliness.
        if random.random() < 0.25:
            self._perform_eye_saccade()
        if random.random() < 0.2:
            self._perform_ear_micromovement()

    def _liveliness_tick(self, now: float) -> None:
        """Push mood-shaped idle motion down to firmware-native liveliness.

        Best-effort and rate-limited by the scheduler; suppressed while the robot
        is talking, following a target, or asleep so it never fights deliberate
        motion.
        """
        composer = getattr(self, "behavior_composer", None)
        if composer is not None and hasattr(composer, "is_pose_locked") and composer.is_pose_locked(now):
            return
        sched = getattr(self, "liveliness", None)
        if sched is None or not getattr(sched, "enabled", False):
            return
        if getattr(self, "_speech_busy", False):
            return
        if self.state.get("follow_active") or self.state.get("is_sleeping"):
            return
        energy = 50.0
        dominant = "neutral"
        try:
            energy = float(self.mood["energy"])
        except Exception:
            pass
        try:
            dominant = self.mood.get_dominant_emotion() or "neutral"
        except Exception:
            pass
        watching = bool(getattr(getattr(self, "gaze", None), "looking_at", ""))
        params = sched.plan(energy=energy, dominant_emotion=dominant, watching=watching)
        if not sched.due(now, params):
            return
        offload(self, "body", self._send_liveliness, now, params, key="liveliness")

    def _send_liveliness(self, now: float, params: dict) -> None:
        centre = {}  # the firmware breathes around the last move; only a brain that is alone says where that is
        if getattr(self.client, "head_arbiter", None) is None:
            centre["pan_center"], centre["tilt_center"] = head_pose(self)
        try:
            self.client.set_liveliness(
                True,
                mode=params["mode"],
                amplitude_deg=params["amplitude_deg"],
                period_ms=params["period_ms"],
                **centre,
            )
            self.liveliness.mark_sent(now, params)
        except Exception:
            pass

    def _perform_eye_saccade(self) -> None:
        """Briefly dart the eyes to a random gaze direction; with a gaze of its own only the lids play."""
        looks = ["look_left", "look_right", "look_up", "look_down", "wink", "wink_left", "wink_right"]
        lids = ["blink", "double_blink"]
        gaze = random.choice(lids if getattr(self, "gaze", None) is not None else looks + lids)
        try:
            self.client.push_interaction_event(f"gesture:{gaze}")
        except Exception:
            pass

    def _perform_ear_micromovement(self) -> None:
        """Nudge the ears toward the current mood pose for ambient liveliness."""
        dominant = "neutral"
        if hasattr(self, "mood") and hasattr(self.mood, "get_dominant_emotion"):
            try:
                dominant = self.mood.get_dominant_emotion() or "neutral"
            except Exception:
                dominant = "neutral"
        try:
            self.client.push_interaction_event(f"emotion:{dominant}")
        except Exception:
            pass

    def _gaze_does(self, name: str) -> bool:
        """The gaze looks at people and around by itself; an animation would swing the head past them."""
        gaze = getattr(self, "gaze", None)
        if gaze is None:
            return False
        if name == "look_around":
            return bool(gaze.look_about(3))
        if name == "vision_focus" and gaze.looking_at:
            self.client.push_interaction_event("gesture:blink")
            return True
        return False

    def _trigger_animation(self, name: str, speed: float = 1.0, loop: bool = False) -> bool:
        if self._gaze_does(name):
            return True
        resp = self.client.run_animation(name, speed=speed, loop=loop)
        return bool(resp and resp.get("ok"))

    def _head_scan_fallback(self) -> None:
        pan = random.randint(60, 120)
        tilt = random.randint(70, 110)
        self.state["current_pan"] = pan
        self.state["current_tilt"] = tilt
        self.client.move_head(pan, tilt)

    def _blink_fallback(self) -> None:
        self.client.push_interaction_event("autonomy.blink")

    def _perform_owner_scan(self) -> None:
        if self._gaze_does("look_around"):
            return
        for pan in (60, 120, 90):
            if getattr(self, "running", True) is False:
                return
            self.client.move_head(pan, self.state["current_tilt"])
            time.sleep(0.2)
