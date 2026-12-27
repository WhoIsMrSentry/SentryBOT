"""
Budgeted background sensor loop for Agent Core.

The old loop read Arduino sensors and VLM cache every tick. At 5 Hz this created
thousands of /arduino/request and /vlm/context/latest entries during PC tests.
This version separates loop tick rate from per-channel polling budgets.
"""
from __future__ import annotations

# --- SentryBOT perception/vision boundary contract ---
PERCEPTION_VISION_COMPATIBILITY = True
PERCEPTION_VISION_BOUNDARY_ROLE = 'agent_core_compat_sensor_loop'
PERCEPTION_VISION_RUNTIME_OWNER = 'raw perception: modules.camera/modules.vlm_bridge; semantic perception: modules.autonomy'
PERCEPTION_VISION_BOUNDARY_REASON = 'SensorFeedbackLoop is still constructed by AgentOrchestrator and updates agent_core WorldState from VLM/camera context. Keep as compatibility helper until AgentOrchestrator dependency is separated.'
# --- End SentryBOT perception/vision boundary contract ---

import logging
import os
import threading
import time
from typing import Optional

from modules.arduino_serial.services.power_state import UNKNOWN, power_summary
from modules.common.failure_log import note_failure
from modules.common.runtime_target import read_cpu_temp_c

logger = logging.getLogger("agent.sensors")


def _safe_float(value, fallback: float, minimum: float = 0.0) -> float:
    try:
        out = float(value)
    except Exception:
        out = float(fallback)
    if out < minimum:
        return float(fallback)
    return out


def _pc_test_mode() -> bool:
    value = os.environ.get("SENTRYBOT_PC_TEST") or os.environ.get("SENTRYBOT_PROFILE") or ""
    return str(value).strip().lower() in {"1", "true", "yes", "pc", "pc-test", "test"}


class SensorFeedbackLoop:
    """Poll hardware and vision cache with independent budgets."""

    def __init__(
        self,
        world_state,
        client=None,
        poll_hz: float = 2.0,
        enabled: bool = True,
        hardware_interval_s: float = 2.0,
        visual_context_interval_s: float = 10.0,
        battery_interval_s: float = 30.0,
        skip_hardware_on_pc: bool = True,
        system1_engine=None,
    ):
        self.world_state = world_state
        self.client = client
        self.enabled = bool(enabled)
        self.loop_interval = 1.0 / max(0.1, _safe_float(poll_hz, 2.0, 0.1))
        self.hardware_interval_s = _safe_float(hardware_interval_s, 2.0, 0.2)
        self.visual_context_interval_s = _safe_float(visual_context_interval_s, 10.0, 1.0)
        self.battery_interval_s = _safe_float(battery_interval_s, 30.0, 1.0)
        self.skip_hardware_on_pc = bool(skip_hardware_on_pc)
        self.system1_engine = system1_engine
        self.running = False
        self.thread: Optional[threading.Thread] = None
        self._last: dict[str, float] = {}

    @property
    def pc_test(self) -> bool:
        return _pc_test_mode()

    def start(self):
        if not self.enabled:
            logger.info("Sensor feedback loop disabled by config.")
            return
        if self.running:
            return
        self._stopped_once = False
        self.running = True
        self.thread = threading.Thread(target=self._poll_loop, daemon=True)
        self.thread.start()
        logger.info(
            "Sensor feedback loop started (tick=%.2fs hardware=%.1fs context=%.1fs pc_test=%s).",
            self.loop_interval,
            self.hardware_interval_s,
            self.visual_context_interval_s,
            self.pc_test,
        )

    def stop(self):
        if getattr(self, "_stopped_once", False) and not getattr(self, "running", False):
            return
        self.running = False
        if self.thread:
            self.thread.join(timeout=2.0)
            self.thread = None
        self._stopped_once = True
        logger.info("Sensor feedback loop stopped.")

    def _due(self, key: str, interval_s: float, now: float) -> bool:
        last = float(self._last.get(key, 0.0) or 0.0)
        if now - last < interval_s:
            return False
        self._last[key] = now
        return True

    def _current_loop_interval(self) -> float:
        """Increase the loop tick rate briefly after a high urgency decision."""
        engine = self.system1_engine
        if engine is None or not getattr(engine, "enabled", False):
            return self.loop_interval
        try:
            telemetry = engine.get_telemetry()
            decisions = telemetry.get("last_decisions", [])
            latest = decisions[-1] if decisions else {}
            urgency = float(latest.get("urgency", 0.0))
            threshold = float(getattr(engine, "high_urgency_threshold", 1.5))
            boost_hz = float(getattr(engine, "sensor_boost_hz", 5.0))
            hold_s = float(getattr(engine, "sensor_boost_hold_s", 8.0))
            decision_age = time.time() - float(latest.get("timestamp", 0.0))
            if urgency >= threshold and decision_age <= hold_s and boost_hz > 0:
                return min(self.loop_interval, 1.0 / boost_hz)
        except (AttributeError, TypeError, ValueError, IndexError):
            logger.debug("Unable to read System 1 urgency for sensor scheduling", exc_info=True)
        return self.loop_interval

    def _read_hardware(self) -> dict:
        updates = {}
        if self.pc_test and self.skip_hardware_on_pc:
            return updates

        try:
            ultra = self.client.read_sensor("ultra_read")
            if ultra and isinstance(ultra, dict):
                dist = ultra.get("cm", ultra.get("distance", -1))
                updates["distance_front_cm"] = float(dist) if dist is not None else -1
            elif ultra is None:
                # Hardware unavailable or degraded — back off
                self._last["hardware"] = time.time() + 10.0
                return updates

            imu = self.client.read_sensor("imu_read")
            if imu and isinstance(imu, dict):
                updates["imu_pitch"] = float(imu.get("pitch", 0))
                updates["imu_roll"] = float(imu.get("roll", 0))

            rfid = self.client.read_sensor("rfid_last")
            if rfid and isinstance(rfid, dict):
                uid = rfid.get("uid")
                if uid:
                    updates["last_rfid"] = str(uid)
        except Exception as exc:
            note_failure("sensor reading", exc, logger)
            self._last["hardware"] = time.time() + 10.0
        return updates

    def _read_battery(self) -> dict:
        """What changes slowly: the battery and the temperatures; None where nobody measured it."""
        if self.pc_test and self.skip_hardware_on_pc:
            return {}
        said = power_summary(self.client.read_sensor("power_status")) or UNKNOWN
        return {
            "battery_percent": said["battery_percent"], "power_source": said["power_source"],
            "body_temp_c": self._warmest_place(), "cpu_temp_c": read_cpu_temp_c(),
        }

    def _warmest_place(self) -> Optional[float]:
        """Of the sensors inside the body; the board answers with one number or null for each."""
        reply = self.client.read_sensor("temp_read")
        measured = [float(one) for one in (reply.get("temps") if isinstance(reply, dict) else None) or [] if isinstance(one, (int, float))]
        return max(measured, default=None)

    def _read_visual_context(self) -> None:
        """Only when the camera runs in another process; here the world state asks it directly."""
        if getattr(self.world_state, "look", None) is not None:
            return
        try:
            view = self.client.get_visual_context()
            if isinstance(view, dict):
                self.world_state.update_scene(view)
        except Exception as exc:
            note_failure("scene reading", exc, logger)

    def _poll_loop(self):
        try:
            from modules.gateway.readiness import is_gateway_stopping, wait_if_booting

            if not wait_if_booting(stop_check=lambda: not self.running, timeout_s=6.0):
                return
        except Exception:
            is_gateway_stopping = lambda: False  # noqa: E731

        while self.running:
            if is_gateway_stopping():
                break
            now = time.time()
            updates = {}
            try:
                if self.client:
                    if self._due("hardware", self.hardware_interval_s, now):
                        updates.update(self._read_hardware())
                    if self._due("battery", self.battery_interval_s, now):
                        updates.update(self._read_battery())
                    if self._due("visual_context", self.visual_context_interval_s, now):
                        self._read_visual_context()

                if updates:
                    self.world_state.update_state(updates)
            except Exception as exc:
                logger.error("Sensor poll error: %s", exc)

            time.sleep(self._current_loop_interval())
