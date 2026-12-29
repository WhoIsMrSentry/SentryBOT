from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict

from modules.arduino_serial.contract import (
    build_buzzer_cmd,
    build_drive_cmd,
    build_laser_cmd,
    build_lcd_cmd,
    build_liveliness_cmd,
    build_simple_cmd,
    build_sound_play_cmd,
    build_stepper_cmd,
    build_track_cmd,
    drive_ttl_ms,
    validate_arduino_payload,
)
from .client_lights import ClientLightsMixin

logger = logging.getLogger("autonomy.client")

_ROBOT_COMMANDS = {"stand", "sit", "home", "zero_now", "estop", "calibrate", "get_state"}
_SENSOR_COMMANDS = {"ultra_read", "imu_read", "rfid_last", "power_status", "temp_read"}


class ClientHardwareMixin(ClientLightsMixin):
    """Hardware, Arduino, NeoPixel, and OLED control methods for ServiceClient."""

    urls: Dict[str, str]
    head_arbiter: Any
    halted_at: float = 0.0
    request_timeouts: Dict[str, Any]
    _post: Callable[..., Any]
    _get: Callable[..., Any]
    _arduino_request: Callable[..., Any]
    _async_post: Callable[..., Any]
    _async_get: Callable[..., Any]

    def move_head(self, pan: float, tilt: float, speed: float = 0.8, source: str = "autonomy", priority: int = 30) -> Dict[str, Any]:
        if self.head_arbiter is not None and hasattr(self.head_arbiter, "move"):
            try:
                res = self.head_arbiter.move(pan=float(pan), tilt=float(tilt), source=source, priority=int(priority))
                if res and res.get("ok"):
                    return res
                # Denied by priority policy: respect the decision. A denial
                # must never fall through to a raw servo write (R2).
                logger.debug("head move denied by arbiter (%s): pan=%s tilt=%s", (res or {}).get("reason"), pan, tilt)
                return {
                    "ok": False,
                    "reason": "arbiter_denied",
                    "detail": res,
                    "pan": float(pan),
                    "tilt": float(tilt),
                }
            except Exception as exc:
                # Arbiter itself is broken (not a policy denial) — degrade.
                logger.debug("direct head_arbiter move failed in autonomy client: %s", exc)

        resp = self._arduino_request(build_track_cmd(head_tilt=float(tilt), head_pan=float(pan)))
        return {"ok": bool((resp or {}).get("ok", False)), "resp": resp}

    def set_liveliness(self, enable: bool, mode: str = "breathe", amplitude_deg=None, period_ms=None, pan_center=None, tilt_center=None) -> Any:
        return self._arduino_request(
            build_liveliness_cmd(
                bool(enable),
                mode=mode,
                amplitude_deg=amplitude_deg,
                period_ms=period_ms,
                pan_center=pan_center,
                tilt_center=tilt_center,
            )
        )

    def set_buzzer(self, out: str = "loud", freq: int = 2200, ms: int = 60) -> Any:
        return self._arduino_request(build_buzzer_cmd(out=out, freq=freq, ms=ms))

    def play_sound(self, name: str, out: str = "loud") -> Any:
        return self._arduino_request(build_sound_play_cmd(name=name, out=out))

    def set_laser(self, on: bool, target: str = "both") -> Any:
        tgt = str(target or "both").strip().lower()
        if not on:
            return self._arduino_request(build_laser_cmd(on=False, both=True))
        if tgt in {"1", "left"}:
            return self._arduino_request(build_laser_cmd(on=True, id_=1))
        if tgt in {"2", "right"}:
            return self._arduino_request(build_laser_cmd(on=True, id_=2))
        return self._arduino_request(build_laser_cmd(on=True, both=True))

    def drive_robot(self, value: float, duration_s: float) -> Any:
        return self._arduino_request(build_drive_cmd(float(value), ttl_ms=drive_ttl_ms(duration_s)))

    def stop_motion(self) -> bool:
        """Ramped wheel stop. Ignores the failure cooldown and retries once; True when the ESP confirmed."""
        self.halted_at = time.time()  # a motion plan already running must not start the wheels again
        for _attempt in range(2):
            data = self._post("arduino", "/request", json=build_drive_cmd(0), params={"timeout": 1.0})
            resp = data.get("resp", data) if isinstance(data, dict) else None
            if isinstance(resp, dict) and resp.get("ok"):
                return True
        return False

    def _piservo_post(self, path: str, params: Dict[str, Any] | None = None) -> Any:
        if "piservo" in self.urls:
            return self._post("piservo", path, params=params)
        gw = str(self.urls.get("gateway") or "").rstrip("/")
        if not gw:
            return None
        try:
            resp = self._get_session().post(f"{gw}/piservo{path}", params=params, timeout=1.0)
            return resp.json() if resp.status_code == 200 else None
        except Exception:
            return None

    def set_ears(self, left: float, right: float) -> Any:
        return self._piservo_post("/set", params={"left": float(left), "right": float(right)})

    def ear_gesture(self, name: str) -> Any:
        return self._piservo_post("/gesture", params={"name": str(name or "wakeword").strip().lower()})

    def ear_reflex(self, angle: float, energy: float = 1.0) -> Any:
        return self._piservo_post("/reflex", params={"angle": float(angle), "energy": float(energy)})

    def set_lcd(self, msg: str = None, top: str = None, bottom: str = None, id: int = 0) -> Any:
        payload = build_lcd_cmd(id_=id, msg=msg, top=top, bottom=bottom)
        return self._arduino_request(payload)

    def set_stepper(self, id: int, mode: str, value: int, drive: int = 200) -> Any:
        return self._arduino_request(build_stepper_cmd(id_=id, mode=mode, value=value, drive=drive))

    def robot_command(self, cmd: str) -> Any:
        cmd_norm = str(cmd or "").strip().lower()
        if cmd_norm not in _ROBOT_COMMANDS:
            logger.debug("Unsupported robot_command requested: %s", cmd)
            return None
        return self._arduino_request(build_simple_cmd(cmd_norm))

    def read_sensor(self, type: str) -> Any:
        cmd_norm = str(type or "").strip().lower()
        if cmd_norm not in _SENSOR_COMMANDS:
            logger.debug("Unsupported sensor command requested: %s", type)
            return None
        return self._arduino_request(build_simple_cmd(cmd_norm))

    def system_control(self, service: str, action: str) -> Any:
        svc = str(service or "").strip().lower()
        act = str(action or "").strip().lower()
        route_map = {
            "speech": {"start": "/speech/start", "stop": "/speech/stop"},
            "wakeword": {"start": "/wakeword/start", "stop": "/wakeword/stop"},
            "autonomy": {"start": "/start", "stop": "/stop"},
            "notifier": {"start": "/start", "stop": "/stop"},
        }
        endpoint = route_map.get(svc, {}).get(act)
        if endpoint:
            return self._post(svc, endpoint)
        return self._post(svc, f"/{act}")

    def arduino_send(self, payload: dict) -> Any:
        err = validate_arduino_payload(payload)
        if err:
            logger.warning("Refused invalid arduino_send payload: %s", err)
            return {"ok": False, "error": err}
        return self._post("arduino", "/send", payload)

    def run_animation(self, name: str, speed: float = 1.0, loop: bool = False) -> Any:
        """Start it; the answer comes after its first step and is ok when the body takes part."""
        return self._post(
            "animate", "/run", params={"name": name, "speed": speed, "loop": loop, "wait": False}, timeout_s=3.0
        )

    async def async_move_head(self, pan: int, tilt: int, speed: float = 0.8) -> dict:
        resp = await self._async_post(
            "arduino", "/request",
            json=build_track_cmd(head_tilt=int(tilt), head_pan=int(pan)),
            params={"timeout": 1.0}
        )
        return {"ok": bool((resp or {}).get("ok", False)), "resp": resp}

    async def async_look_around(self) -> dict:
        steps = [(60, 90), (90, 90), (120, 90), (90, 90), (90, 70), (90, 110)]
        results = []
        import asyncio
        for pan, tilt in steps:
            res = await self.async_move_head(pan, tilt)
            results.append({"pan": pan, "tilt": tilt, "ok": res.get("ok", False)})
            await asyncio.sleep(0.6)
        return {"ok": all(r["ok"] for r in results), "steps": results}

    async def async_get_sensor_data(self) -> dict:
        try:
            url = self.urls.get("arduino", "")
            if not url:
                return {"error": "arduino url not configured"}
            from modules.common.http_client import get_http_client
            client = get_http_client(url, 2.0)
            resp = await client.post(
                "/emergency",
                json=build_simple_cmd("ultra_read"),
                timeout=2.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                return {"distance_cm": data.get("cm"), "raw": data}
        except Exception as e:
            logger.debug("async_get_sensor_data failed: %s", e)
        return {"distance_cm": None}

    async def async_animate(self, name: str, speed: float = 1.0, loop: bool = False) -> dict:
        return await self._async_post(
            "animate", "/run",
            params={"name": name, "speed": speed, "loop": str(bool(loop)).lower(), "wait": "false"},
            timeout=3.0,
        )
