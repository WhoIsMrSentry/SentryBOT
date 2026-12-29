"""Head control arbiter for SentryBOT.

All pan/tilt requests go through this arbiter which enforces:
* Priority ordering (safety > owner > speaker > agent > idle)
* Servo clamping (safe range)
* Rate limiting (max N commands/s)
* Deadband (suppress tiny movements)
* Smooth interpolation (only for continuous tracking commands)
* Source locking (e.g. owner follow lock)
* Duplicate suppression
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Deque, Dict, NamedTuple, Optional, Tuple

from modules.common.failure_log import note_failure

logger = logging.getLogger("vlm_bridge.head_arbiter")

Easing = Tuple[float, float]  # degrees, degrees per second
_EASE_STEP_S = 0.01
_EASE_MAX_S = 6.0  # every move is over by then


class _Move(NamedTuple):
    number: int
    started: float
    start: Tuple[Easing, Easing]  # both servos at that moment
    target: Tuple[float, float]


@dataclass
class HeadCommand:
    pan: float
    tilt: float
    source: str = "autonomy"
    priority: int = 30
    ttl_s: float = 2.0
    created_at: float = 0.0
    smooth: bool = False  # continuous tracking: approach the target in steps instead of jumping

    def __post_init__(self):
        if self.created_at <= 0:
            self.created_at = time.time()

    @property
    def expired(self) -> bool:
        return time.time() > self.created_at + self.ttl_s


try:
    from modules.agent_core.services.action_arbiter import ActionPriority
    _SOURCE_PRIORITY = {
        "manual": int(ActionPriority.MANUAL),
        "safety": int(ActionPriority.SAFETY),
        "owner_follow": int(ActionPriority.OWNER_FOLLOW),
        "active_speaker": int(ActionPriority.ACTIVE_SPEAKER),
        "agent_core": int(ActionPriority.AGENT_TOOL),
        "sound_direction": int(ActionPriority.FRIEND),
        "vlm_interest": int(ActionPriority.VLM_INTEREST),
        "autonomy": int(ActionPriority.AUTONOMY_IDLE),
        "idle": int(ActionPriority.IDLE),
    }
except Exception:
    _SOURCE_PRIORITY = {
        "manual": 100, "safety": 95, "owner_follow": 85,
        "active_speaker": 75, "agent_core": 65, "sound_direction": 60,
        "vlm_interest": 50,
        "autonomy": 30, "idle": 20,
    }
_SOURCE_PRIORITY["animate"] = 90  # an animation is not pulled apart by gazes; safety and a person still win


class HeadControlArbiter:
    """Thread-safe head movement arbiter with priority and clamping."""

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        cfg = config or {}
        follow_cfg = cfg.get("follow", cfg)

        self.min_pan = float(follow_cfg.get("min_pan", 35))
        self.max_pan = float(follow_cfg.get("max_pan", 145))
        self.min_tilt = float(follow_cfg.get("min_tilt", 65))
        self.max_tilt = float(follow_cfg.get("max_tilt", 125))
        self.center_pan = float(follow_cfg.get("center_pan", 90))
        self.center_tilt = float(follow_cfg.get("center_tilt", 90))
        self.deadband_deg = float(follow_cfg.get("deadband_deg", 2.0))
        self.smooth_alpha = float(follow_cfg.get("smooth_alpha", 0.5))
        self.max_rate_hz = float(follow_cfg.get("max_rate_hz", 10.0))

        self.servo_deg_per_s = max(1.0, float(follow_cfg.get("servo_deg_per_s", 60.0)))
        self.servo_accel_deg_s2 = max(0.0, float(follow_cfg.get("servo_accel_deg_s2", 0.0)))  # 0: at full speed at once

        self._lock = threading.Lock()
        # Approved moves; the servos ease, so where the head really is lags behind the command.
        self._moves: Deque[_Move] = deque(maxlen=32)
        self._move_count = 0
        self._last_cmd_priority = 0
        self._last_cmd_source = ""
        self._current_pan = self.center_pan
        self._current_tilt = self.center_tilt
        self._last_cmd_time: float = 0.0
        self._last_pan_sent: float = self.center_pan
        self._last_tilt_sent: float = self.center_tilt
        self._last_target_pan: float = self.center_pan
        self._last_target_tilt: float = self.center_tilt
        self._source_lock: Optional[str] = None
        self._source_lock_until: float = 0.0
        self._source_lock_explicit: bool = False
        self._move_fn: Optional[Callable] = None
        self._active_lock_ttl_s = max(0.0, float(follow_cfg.get("active_lock_ttl_s", 2.0)))

    def set_move_callback(self, fn: Callable) -> None:
        with self._lock:
            self._move_fn = fn

    def request_move(self, cmd: HeadCommand) -> Dict[str, Any]:
        """Decide on a move and send it through the callback."""
        with self._lock:
            result = self._evaluate_locked(cmd)
            move_fn = self._move_fn
        if not result.get("ok") or move_fn is None:
            return result
        try:
            reply = move_fn(result["pan"], result["tilt"])
            if isinstance(reply, dict) and reply.get("ok") is False:
                raise RuntimeError(str(reply.get("err") or reply.get("error") or "rejected"))
        except Exception as exc:
            note_failure("head move", exc, logger)
            self.discard(result["move"])
            return {"ok": False, "reason": "move_error", "error": str(exc)}
        return result

    def authorize(
        self, pan: float, tilt: float, source: str = "autonomy", priority: int = 30
    ) -> Dict[str, Any]:
        """Decide on a move that the caller sends itself; if that fails, `discard` its ``move`` number."""
        with self._lock:
            return self._evaluate_locked(HeadCommand(pan=pan, tilt=tilt, source=source, priority=priority))

    def discard(self, number: Optional[int]) -> None:
        """This approved move never reached the servos; others may have been approved in the meantime."""
        with self._lock:
            moves = list(self._moves)
            failed = next((move for move in moves if move.number == number), None)
            if failed is None:
                return
            self._moves.clear()
            for move in moves:
                if move.number > failed.number:  # it did not begin where the failed one was thought to be
                    start = self._servos_locked(move.started) if self._moves else failed.start
                    move = move._replace(start=start)
                if move.number != failed.number:
                    self._moves.append(move)
            if failed is moves[-1]:  # let the same target through again
                self._last_pan_sent = self._last_tilt_sent = math.nan
                self._last_cmd_time = 0.0
                self._current_pan, self._current_tilt = (
                    self._moves[-1].target if self._moves else (self.center_pan, self.center_tilt)
                )

    @property
    def last_move(self) -> Tuple[float, str]:
        """When the head was moved last and who asked for it."""
        with self._lock:
            return self._last_cmd_time, self._last_cmd_source

    def position_at(self, ts: float) -> Tuple[float, float]:
        """Estimated (pan, tilt) of the easing servos at a moment in the recent past."""
        with self._lock:
            pan, tilt = self._servos_locked(ts)
        return pan[0], tilt[0]

    def _servos_locked(self, ts: float) -> Tuple[Easing, Easing]:
        """Position and speed of both servos at a moment."""
        for _number, started, (pan, tilt), target in reversed(self._moves):
            if started <= ts:
                return self._ease(pan, target[0], ts - started), self._ease(tilt, target[1], ts - started)
        return self._moves[0].start if self._moves else ((self._current_pan, 0.0), (self._current_tilt, 0.0))

    def _ease(self, start: Easing, target: float, seconds: float) -> Easing:
        """The same rule as ``ServoEase`` in the firmware: limited speed and limited acceleration."""
        pos, vel = start
        if self.servo_accel_deg_s2 <= 0.0:
            reach = self.servo_deg_per_s * seconds
            return pos + max(-reach, min(reach, target - pos)), 0.0
        gain = self.servo_accel_deg_s2 * _EASE_STEP_S  # most the speed can change in one step
        for _ in range(int(min(seconds, _EASE_MAX_S) / _EASE_STEP_S + 0.5)):
            left = target - pos
            if abs(left) < 0.01 and abs(vel) <= gain:
                return target, 0.0
            stop = math.sqrt(gain * gain / 4 + 2 * self.servo_accel_deg_s2 * abs(left)) - gain / 2
            wanted = min(stop, self.servo_deg_per_s, abs(left) / _EASE_STEP_S)
            vel += max(-gain, min(gain, math.copysign(wanted, left) - vel))
            pos += vel * _EASE_STEP_S
        return pos, vel

    def move(self, pan: float, tilt: float, source: str = "autonomy", priority: int = 30) -> Dict[str, Any]:
        return self.request_move(HeadCommand(pan=pan, tilt=tilt, source=source, priority=priority))

    def lock_source(self, source: str, duration_s: float = 30.0) -> None:
        with self._lock:
            self._source_lock = source
            self._source_lock_until = time.time() + duration_s
            self._source_lock_explicit = True

    def unlock(self, source: Optional[str] = None) -> None:
        """End a lease; with ``source`` only if it still belongs to that one."""
        with self._lock:
            if source is not None and self._source_lock != source:
                return
            self._source_lock = None
            self._source_lock_until = 0.0
            self._source_lock_explicit = False

    @property
    def current_position(self) -> Dict[str, float]:
        with self._lock:
            return {"pan": self._current_pan, "tilt": self._current_tilt}

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "pan": self._current_pan, "tilt": self._current_tilt,
                "source_lock": self._source_lock,
                "lock_remaining_s": max(0, self._source_lock_until - time.time()),
            }

    def _evaluate_locked(self, cmd: HeadCommand) -> Dict[str, Any]:
        now = time.time()
        if cmd.expired:
            return {"ok": False, "reason": "expired"}

        eff_pri = cmd.priority or _SOURCE_PRIORITY.get(cmd.source, 0)

        # Source lock check
        if self._source_lock and self._source_lock_until > now:
            locked_pri = _SOURCE_PRIORITY.get(self._source_lock, 0)
            if eff_pri < locked_pri and cmd.source != self._source_lock:
                return {"ok": False, "reason": "source_locked", "locked_by": self._source_lock}
        elif self._source_lock and self._source_lock_until <= now:
            self._source_lock = None
            self._source_lock_explicit = False

        # Rate limit; a more important source never waits for a less important one
        min_interval = 1.0 / max(1, self.max_rate_hz)
        if now - self._last_cmd_time < min_interval and eff_pri <= self._last_cmd_priority:
            return {"ok": False, "reason": "rate_limited"}

        # Clamp requested target
        target_pan = max(self.min_pan, min(self.max_pan, float(cmd.pan)))
        target_tilt = max(self.min_tilt, min(self.max_tilt, float(cmd.tilt)))

        # Deadband: allow settling when target stays the same until within 0.5 deg,
        # while suppressing small target jitter inside deadband around last sent pose.
        same_target = (
            abs(target_pan - self._last_target_pan) < 0.25
            and abs(target_tilt - self._last_target_tilt) < 0.25
        )
        pan_err = abs(target_pan - self._last_pan_sent)
        tilt_err = abs(target_tilt - self._last_tilt_sent)
        if same_target:
            if pan_err < 0.5 and tilt_err < 0.5:
                return {"ok": False, "reason": "deadband"}
        elif pan_err < self.deadband_deg and tilt_err < self.deadband_deg:
            return {"ok": False, "reason": "deadband"}

        # Tracking eases toward the target; snap the final small residual to avoid lock-out
        keep = self.smooth_alpha if cmd.smooth else 0.0
        pan = self._current_pan * keep + target_pan * (1.0 - keep)
        tilt = self._current_tilt * keep + target_tilt * (1.0 - keep)
        if abs(target_pan - pan) < 0.5:
            pan = target_pan
        if abs(target_tilt - tilt) < 0.5:
            tilt = target_tilt
        pan = max(self.min_pan, min(self.max_pan, round(pan, 1)))
        tilt = max(self.min_tilt, min(self.max_tilt, round(tilt, 1)))

        # Auto-protect active high-priority follow/speaker leases against background idle drift
        # without clobbering an explicit lock_source() lease from another caller.
        if self._active_lock_ttl_s > 0.0 and cmd.source in ("active_speaker", "owner_follow"):
            locked_pri = _SOURCE_PRIORITY.get(self._source_lock or "", 0)
            if not self._source_lock or self._source_lock_until <= now:
                self._source_lock = cmd.source
                self._source_lock_until = now + self._active_lock_ttl_s
                self._source_lock_explicit = False
            elif self._source_lock == cmd.source:
                self._source_lock_until = max(self._source_lock_until, now + self._active_lock_ttl_s)
            elif not self._source_lock_explicit and eff_pri > locked_pri:
                self._source_lock = cmd.source
                self._source_lock_until = now + self._active_lock_ttl_s

        self._move_count += 1
        self._moves.append(_Move(self._move_count, now, self._servos_locked(now), (pan, tilt)))
        self._current_pan = pan
        self._current_tilt = tilt
        self._last_pan_sent = pan
        self._last_tilt_sent = tilt
        self._last_target_pan = target_pan
        self._last_target_tilt = target_tilt
        self._last_cmd_time = now
        self._last_cmd_priority = eff_pri
        self._last_cmd_source = cmd.source

        return {"ok": True, "pan": pan, "tilt": tilt, "move": self._move_count}


__all__ = ["HeadControlArbiter", "HeadCommand"]
