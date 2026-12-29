from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger("agent.tools.hardware")


_COLOR_NAME_MAP: Dict[str, List[int]] = {
    "black": [0, 0, 0],
    "off": [0, 0, 0],
    "white": [255, 255, 255],
    "red": [255, 0, 0],
    "green": [0, 255, 0],
    "blue": [0, 0, 255],
    "yellow": [255, 255, 0],
    "orange": [255, 128, 0],
    "purple": [128, 0, 255],
    "pink": [255, 64, 128],
    "cyan": [0, 255, 255],
    "teal": [0, 128, 128],
    "magenta": [255, 0, 255],
    "warm": [255, 160, 80],
    "calm": [60, 120, 255],
    "kırmızı": [255, 0, 0],
    "kirmizi": [255, 0, 0],
    "yeşil": [0, 255, 0],
    "yesil": [0, 255, 0],
    "mavi": [0, 0, 255],
    "sarı": [255, 255, 0],
    "sari": [255, 255, 0],
    "turuncu": [255, 128, 0],
    "mor": [128, 0, 255],
    "pembe": [255, 64, 128],
    "beyaz": [255, 255, 255],
    "siyah": [0, 0, 0],
    "kapali": [0, 0, 0],
    "kapalı": [0, 0, 0],
}


def _clamp_rgb_channel(value: Any) -> int:
    try:
        return max(0, min(255, int(value)))
    except Exception:
        return 0


def _normalize_rgb(color: Any) -> Optional[List[int]]:
    """Accept RGB arrays/tuples or common color names and return [r, g, b]."""
    if color is None or color == "":
        return None
    if isinstance(color, str):
        key = color.strip().lower().replace(" ", "_").replace("-", "_")
        if key.startswith("#") and len(key) == 7:
            try:
                return [int(key[1:3], 16), int(key[3:5], 16), int(key[5:7], 16)]
            except Exception:
                return None
        return list(_COLOR_NAME_MAP.get(key, [0, 0, 0]))
    if isinstance(color, Sequence) and not isinstance(color, (bytes, bytearray, str)):
        vals = list(color)[:3]
        while len(vals) < 3:
            vals.append(0)
        return [_clamp_rgb_channel(vals[0]), _clamp_rgb_channel(vals[1]), _clamp_rgb_channel(vals[2])]
    return None


def _not_done(answer: Any) -> str:
    """Why the board did not do it; empty when it did."""
    if answer is None:
        return "the board does not answer (disconnected)"
    if isinstance(answer, dict) and answer.get("ok") is False:
        return str(answer.get("err") or answer.get("error") or answer.get("message") or "the board refused")
    return ""


class HardwareToolsMixin:
    """Hardware and system tools for ToolRegistry.

    LLM-facing physical actions must not write hardware directly when an
    arbiter/action path exists. This mixin keeps compatibility methods but
    routes shared outputs through the action arbiter where possible.
    """

    def play_sound(self, name: str) -> str:
        if not self.client:
            return "Error: Hardware client disconnected."
        refused = _not_done(self.client.play_sound(name))
        return f"The sound was not played: failed, {refused}" if refused else f"Playing sound: {name}."

    def set_lights(self, effect: str, color: Any = None) -> str:
        """Queue a light action through ActionArbiter instead of direct LED writes."""
        effect_name = str(effect or "BREATHE").strip().upper()
        if effect_name not in {
            "COMET",
            "PULSE",
            "WAVE",
            "SOLID",
            "OFF",
            "BREATHE",
            "RANDOM_BLINK",
            "TWINKLE",
        }:
            effect_name = "BREATHE"
        rgb = _normalize_rgb(color)
        if effect_name == "OFF":
            rgb = [0, 0, 0]
        payload: Dict[str, Any] = {"effect": effect_name, "order": True}
        if rgb is not None:
            payload["color"] = rgb
        result = self.queue_action(
            "lights",
            priority=60,
            ttl_ms=3000,
            payload=payload,
        )
        if result.startswith("Action queued"):
            return f"Lights queued: {effect_name} RGB={rgb if rgb is not None else 'default'}"
        return result

    def _send_arduino_request(self, payload: Dict[str, Any], timeout: float = 1.0) -> Any:
        public_fn = getattr(self.client, "arduino_request", None) if self.client is not None else None
        if callable(public_fn):
            return public_fn(payload, timeout=timeout)
        return self._http.arduino_request(payload, timeout=timeout)

    def print_to_lcd(self, top: str, bottom: str) -> str:
        if not self.client:
            return "Error: Hardware client disconnected."
        try:
            from modules.arduino_serial.contract import build_lcd_cmd

            refused = _not_done(self._send_arduino_request(build_lcd_cmd(top=top, bottom=bottom)))
            if refused:
                return f"Failed to print to LCD: {refused}"
            return f"Printed to LCD: '{top}' / '{bottom}'"
        except Exception as e:
            return f"Failed to print to LCD: {e}"

    def get_last_rfid(self) -> str:
        if not self.client:
            return "Error: Hardware client disconnected."
        try:
            from modules.arduino_serial.contract import build_simple_cmd

            resp = self._send_arduino_request(build_simple_cmd("rfid_last"))
            if isinstance(resp, dict) and resp.get("ok"):
                return f"Last RFID: {resp.get('rfid', 'None')}"
            return f"Last RFID Response: {resp}"
        except Exception as e:
            return f"Failed to get RFID: {e}"

    def get_sensor_data(self) -> str:
        state = self.world_state.get_state()
        level = state.get("battery_percent")
        bat = f"{level}%" if level is not None else "not in use, plugged in" if state.get("power_source") == "adapter" else "unknown"
        dist_info = "Distance unknown"
        if self.client:
            ultra = self.client.read_sensor("ultra_read")
            if ultra and "cm" in str(ultra):
                dist_info = f"Obstacle at {ultra}"
        return f"Battery: {bat}. {dist_info}"

    def _submit_action(self, action_type: str, payload: Dict[str, Any], *, priority: int, ttl_ms: int) -> Any:
        """What the arbiter says to an action. A kind nobody carries out is refused, not promised."""
        kind = str(action_type or "").strip()
        arbiter = getattr(self, "action_arbiter", None)
        if arbiter is None:
            wanted = {"type": kind, "priority": priority, "ttl_ms": ttl_ms, "payload": payload, "source": "agent_core"}
            resp = self._http.post("agent/actions/queue", json_data=wanted, timeout=4.0)
            return resp.json() if resp.status_code == 200 else {"ok": False, "reason": f"HTTP {resp.status_code}"}
        if kind not in arbiter.action_types:
            return {"ok": False, "reason": f"nothing carries out {kind!r}; there are {', '.join(arbiter.action_types)}"}
        from modules.agent_core.services.action_arbiter import ActionRequest

        return arbiter.submit(
            ActionRequest(type=kind, source="agent_core", priority=int(priority), ttl_ms=int(ttl_ms), payload=dict(payload))
        )

    def play_animation(self, name: str = "dance") -> str:
        """Dance, do a trick or play another animation; says honestly when the body cannot take part."""
        wanted = str(name or "dance").strip().lower()
        try:
            data = self._submit_action("animation", {"name": wanted}, priority=70, ttl_ms=3000)
        except Exception as exc:
            return f"Nothing was played: failed, {exc}"
        if data.get("reason") == "duplicate":
            return "It plays already."
        show = data.get("result") if isinstance(data.get("result"), dict) else {}
        if show.get("ok"):
            long = f"{float(show.get('duration_s') or 0):.0f} s"
            return f"You now do this: {show.get('about', wanted)} ({long}), with head, ears, eyes and lights. The wheels stay still."
        if show.get("status") == "running":
            return f"The head does not move: failed, {show.get('reason')}. Only eyes, ears and lights do {show.get('about', wanted)}."
        return f"Nothing was played: failed, {data.get('reason') or data.get('error') or 'refused'}"

    def queue_action(
        self,
        action_type: str,
        priority: int = 50,
        ttl_ms: int = 5000,
        payload: dict = None,
    ) -> str:
        """Submit an action to the action arbiter (in-process when bound, HTTP fallback)."""
        try:
            data = self._submit_action(action_type, payload or {}, priority=priority, ttl_ms=ttl_ms)
            if isinstance(data, dict) and data.get("ok") is True:
                nested = data.get("result")
                if isinstance(nested, dict) and nested.get("ok") is False:
                    err_reason = (
                        nested.get("reason")
                        or nested.get("error")
                        or (nested.get("resp").get("err") if isinstance(nested.get("resp"), dict) else None)
                        or "handler_failed"
                    )
                    return f"Queue action failed: {err_reason}"
                action_id = data.get("action_id", "unknown")
                return f"Action queued: {action_id}"
            reason = (
                (data.get("reason") or data.get("error") or data.get("message") or "unknown")
                if isinstance(data, dict)
                else "unknown"
            )
            return f"Queue action failed ({reason}): rejected"
        except Exception as exc:
            return f"Queue action failed: {exc}"

    def get_action_status(self) -> str:
        try:
            arbiter = getattr(self, "action_arbiter", None)
            if arbiter is not None:
                return str({"ok": True, "exclusive_locks": arbiter.get_exclusive_status()})
            resp = self._http.get("agent/actions/status", timeout=2.0)
            if resp.status_code == 200:
                return str(resp.json())
            return f"Action status failed: HTTP {resp.status_code}"
        except Exception as exc:
            return f"Action status failed: {exc}"

    def cancel_action(self, action_id: str) -> str:
        kept = "stop_telling" if str(action_id).startswith("watch_") else "cancel_reminder" if str(action_id).isdigit() else ""
        if kept and hasattr(self, kept):  # a small model takes the wrong tool, and an unknown action counts as cancelled
            return getattr(self, kept)(str(action_id))
        try:
            arbiter = getattr(self, "action_arbiter", None)
            if arbiter is not None:
                ok = bool(arbiter.cancel(str(action_id)))
                return str({"ok": ok, "action_id": str(action_id)})
            resp = self._http.post(
                "agent/actions/cancel",
                json_data={"action_id": str(action_id)},
                timeout=2.0,
            )
            if resp.status_code == 200:
                return str(resp.json())
            return f"Cancel action failed: HTTP {resp.status_code}"
        except Exception as exc:
            return f"Cancel action failed: {exc}"

    def robot_posture(self, posture: str) -> str:
        """Change physical leg posture (stand/sit/home/estop) via arbiter or Arduino contract."""
        pos = str(posture or "").strip().lower()
        if pos not in {"stand", "sit", "home", "estop"}:
            return f"Error: invalid posture '{posture}'."
        if getattr(self, "action_arbiter", None) is not None:
            return self.queue_action("legs_posture", priority=75 if pos == "estop" else 60, payload={"posture": pos})
        if not self.client and self._http is None:
            return "Error: Hardware client disconnected."
        from modules.arduino_serial.contract import build_simple_cmd

        resp = self._send_arduino_request(build_simple_cmd(pos), timeout=1.5)
        return f"Posture '{pos}' executed. Response: {resp}"

    def move_body(self, direction: str, speed: int = 60, steps: int = 200) -> str:
        """Drive or turn robot body safely via SafetyFilter and ActionArbiter."""
        dir_norm = str(direction or "").strip().lower()
        if dir_norm not in {"forward", "backward", "left", "right", "stop"}:
            return f"Error: invalid direction '{direction}'."
        safe_speed = abs(self.safety.clamp_stepper(int(speed or 0))) if hasattr(self, "safety") else int(speed or 60)
        safe_steps = max(20, min(2000, int(steps or 200)))
        if getattr(self, "action_arbiter", None) is not None:
            return self.queue_action(
                "legs_move",
                priority=80 if dir_norm == "stop" else 60,
                payload={"direction": dir_norm, "speed": safe_speed, "steps": safe_steps},
            )
        from modules.arduino_serial.contract import build_drive_cmd, build_turn_cmd, drive_ttl_ms

        if dir_norm == "stop" or safe_speed == 0:
            resp = self._send_arduino_request(build_drive_cmd(0))  # ramped stop; posture 'estop' is the e-stop
            return f"Stop executed. Response: {resp}"
        if dir_norm in {"forward", "backward"}:
            val = safe_speed if dir_norm == "forward" else -safe_speed
            resp = self._send_arduino_request(build_drive_cmd(val, ttl_ms=drive_ttl_ms(safe_steps / safe_speed)))
            return f"Drive '{dir_norm}' speed={safe_speed}. Response: {resp}"
        sign = 1 if dir_norm == "right" else -1
        resp = self._send_arduino_request(build_turn_cmd(sign * safe_steps, speed=safe_speed))
        return f"Turn '{dir_norm}' steps={safe_steps} speed={safe_speed}. Response: {resp}"

    def control_laser(self, state: str, target: str = "both", duration_s: float = 2.0) -> str:
        """Turn pointer laser(s) on/off with SafetyFilter duration limit."""
        st = str(state or "off").strip().lower()
        tgt = str(target or "both").strip().lower()
        if st not in {"on", "off"}:
            return f"Error: invalid laser state '{state}'."
        if tgt not in {"both", "left", "right"}:
            tgt = "both"
        dur = self.safety.clamp_laser_duration(float(duration_s or 2.0)) if hasattr(self, "safety") else min(2.0, float(duration_s or 2.0))
        if getattr(self, "action_arbiter", None) is not None:
            return self.queue_action(
                "laser",
                priority=60,
                ttl_ms=int(dur * 1000) + 1000,
                payload={"on": st == "on", "target": tgt, "duration_s": dur},
            )
        from modules.arduino_serial.contract import build_laser_cmd

        if st == "off":
            resp = self._send_arduino_request(build_laser_cmd(on=False, both=True))
            if not resp or (isinstance(resp, dict) and resp.get("ok") is False):
                return f"Lasers off command failed: {resp}"
            return f"Lasers turned off. Response: {resp}"
        cmd = (
            build_laser_cmd(on=True, id_=1)
            if tgt == "left"
            else build_laser_cmd(on=True, id_=2)
            if tgt == "right"
            else build_laser_cmd(on=True, both=True)
        )
        resp = self._send_arduino_request(cmd)
        if not resp or (isinstance(resp, dict) and resp.get("ok") is False):
            return f"Laser {tgt} command failed: {resp}"
        return f"Laser {tgt} turned on (duration<={dur:.1f}s). Response: {resp}"

    def move_ears(self, left: Optional[int] = None, right: Optional[int] = None, gesture: str = "") -> str:
        """Control Pi GPIO ear servos via angles or preset gesture."""
        gest = str(gesture or "").strip().lower()
        if getattr(self, "action_arbiter", None) is not None:
            payload: Dict[str, Any] = {}
            if gest:
                payload["gesture"] = gest
            if left is not None:
                payload["left"] = self.safety.clamp_servo(left) if hasattr(self, "safety") else int(left)
            if right is not None:
                payload["right"] = self.safety.clamp_servo(right) if hasattr(self, "safety") else int(right)
            return self.queue_action("ears", priority=55, payload=payload)
        try:
            if gest:
                resp = self._http.post("piservo/gesture", params={"name": gest}, timeout=1.5)
                return f"Ear gesture '{gest}' status={resp.status_code}"
            l_val = self.safety.clamp_servo(90 if left is None else left) if hasattr(self, "safety") else int(90 if left is None else left)
            r_val = self.safety.clamp_servo(90 if right is None else right) if hasattr(self, "safety") else int(90 if right is None else right)
            resp = self._http.post("piservo/set", params={"left": l_val, "right": r_val}, timeout=1.5)
            return f"Ears moved to left={l_val}, right={r_val} status={resp.status_code}"
        except Exception as exc:
            return f"Failed to move ears: {exc}"

    def play_buzzer(self, frequency: int = 2200, duration_ms: int = 80, cute_sound: str = "") -> str:
        """Play a hardware buzzer tone or named cute sound via Arduino contract."""
        cute = str(cute_sound or "").strip()
        freq = max(100, min(10000, int(frequency or 2200)))
        ms = max(10, min(2000, int(duration_ms or 80)))
        if getattr(self, "action_arbiter", None) is not None:
            return self.queue_action(
                "audio_hw",
                priority=55,
                payload={"cute_sound": cute, "frequency": freq, "duration_ms": ms},
            )
        from modules.arduino_serial.contract import build_buzzer_cmd, build_cute_cmd

        cmd = build_cute_cmd(cute) if cute else build_buzzer_cmd(freq=freq, ms=ms)
        resp = self._send_arduino_request(cmd)
        return f"Audio hardware triggered ({cute or f'{freq}Hz/{ms}ms'}). Response: {resp}"
