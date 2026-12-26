from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import logging
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from modules.common.failure_log import note_failure


logger = logging.getLogger("expression.output_bridge")


class ExpressionOutputBridge:
    def __init__(self, engine: Any, cfg: Optional[Dict[str, Any]] = None) -> None:
        self.engine = engine
        base = getattr(engine, "cfg", {}) if engine is not None else {}
        ob_raw = base.get("output_bridge", {}) if isinstance(base, dict) else {}
        configured = ob_raw if isinstance(ob_raw, dict) else {}
        self.cfg = dict(configured)
        if isinstance(cfg, dict):
            self.cfg.update(cfg)
        self.enabled = bool(self.cfg.get("enabled", True))
        self.gateway_url = str(self.cfg.get("gateway_url") or "http://127.0.0.1:8080").rstrip("/")
        self.timeout_s = float(self.cfg.get("timeout_s", 0.8))
        self.endpoints = {
            "neopixel": "/neopixel/companion/mode",
            "oled_faces": "/oled_faces/event",
            "piservo": "/piservo/gesture",
        }
        custom = self.cfg.get("endpoints") if isinstance(self.cfg.get("endpoints"), dict) else {}
        self.endpoints.update({str(k): str(v) for k, v in custom.items()})
        self._last_apply: Dict[str, Any] = {"ok": True, "applied": False, "reason": "never_applied"}
        self._sent_sig: Dict[str, str] = {}  # component -> last action it accepted
        self._lock = threading.Lock()
        self._apply_lock = threading.Lock()
        self._send_executor: Optional[ThreadPoolExecutor] = None
        self._bg_executor: Optional[ThreadPoolExecutor] = None

    def _get_send_executor(self) -> ThreadPoolExecutor:
        with self._lock:
            if self._send_executor is None:
                self._send_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="ExprBridgeSend")
            return self._send_executor

    def _get_bg_executor(self) -> ThreadPoolExecutor:
        with self._lock:
            if self._bg_executor is None:
                self._bg_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ExprBridgeBg")
            return self._bg_executor

    def close(self) -> None:
        with self._lock:
            send_ex, self._send_executor = self._send_executor, None
            bg_ex, self._bg_executor = self._bg_executor, None
        for ex in (bg_ex, send_ex):
            if ex is not None:
                try:
                    ex.shutdown(wait=False, cancel_futures=True)
                except Exception:
                    pass

    def status(self) -> Dict[str, Any]:
        with self._lock:
            last_apply = dict(self._last_apply)
        return {
            "ok": True,
            "enabled": self.enabled,
            "gateway_url": self.gateway_url,
            "endpoints": dict(self.endpoints),
            "last_apply": last_apply,
        }

    def plan(self) -> Dict[str, Any]:
        payload = self.engine.get_state()
        state = payload.get("state") if isinstance(payload.get("state"), dict) else {}
        targets = payload.get("targets") if isinstance(payload.get("targets"), dict) else {}
        actions = self._actions(targets, state)
        return {"ok": True, "state": state, "targets": targets, "actions": actions}

    def apply(self, **_: Any) -> Dict[str, Any]:
        if not self.enabled:
            return self._remember(False, "bridge_disabled", [])
        with self._apply_lock:  # planned inside, so the newest state is always the last one sent
            plan = self.plan()
            sigs = {a["component"]: json.dumps(a, sort_keys=True, default=str) for a in plan["actions"]}
            pending = [a for a in plan["actions"] if self._sent_sig.get(a["component"]) != sigs[a["component"]]]
            if not pending:
                return self._remember(True, "unchanged", [])
            results = list(self._get_send_executor().map(self._send, pending))
            for result in results:
                component = result["component"]
                self._sent_sig[component] = sigs[component] if result.get("ok") else ""
                if not result.get("ok"):
                    note_failure(f"expression output {component}", result.get("error"), logger)
        ok = all(bool(result.get("ok")) for result in results)
        result = self._remember(ok, "applied" if ok else "output_failed", results)
        result["plan"] = plan
        return result

    def apply_async(self) -> None:
        if not self.enabled:
            return
        try:
            self._get_bg_executor().submit(self.apply)
        except Exception:
            pass

    def _actions(self, targets: Dict[str, Any], state: Dict[str, Any]) -> List[Dict[str, Any]]:
        led = targets.get("led") if isinstance(targets.get("led"), dict) else {}
        oled = targets.get("oled") if isinstance(targets.get("oled"), dict) else {}
        pose = targets.get("pose") if isinstance(targets.get("pose"), dict) else {}
        return [
            {
                "component": "neopixel",
                "method": "POST",
                "path": self.endpoints["neopixel"],
                "payload": {"mode": self._led_mode(led.get("mode")), "eye_color": str(led.get("color") or "#4060ff")},
            },
            {
                "component": "oled_faces",
                "method": "POST",
                "path": self.endpoints["oled_faces"],
                "payload": {
                    "type": f"emotion:{str(oled.get('mood') or state.get('emotion') or 'neutral')}",
                    "data": {"attention": str(oled.get("attention") or state.get("attention") or "idle")},
                },
            },
            {
                "component": "piservo",
                "method": "POST",
                "path": self.endpoints["piservo"] + "?" + urlencode({"name": str(pose.get("ear_gesture") or "idle")}),
                "payload": None,
            },
        ]

    @staticmethod
    def _led_mode(value: Any) -> str:
        mode = str(value or "eye").strip().lower()
        if mode in {"off", "listen", "thinking", "eye", "breathe", "wake_spin", "wake_chase"}:
            return mode
        return "eye"

    def _send(self, action: Dict[str, Any]) -> Dict[str, Any]:
        data = None
        headers: Dict[str, str] = {}
        if action.get("payload") is not None:
            data = json.dumps(action["payload"], ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(
            self.gateway_url + str(action["path"]),
            data=data,
            headers=headers,
            method=str(action.get("method") or "POST"),
        )
        try:
            with urlopen(request, timeout=self.timeout_s) as response:
                body = response.read().decode("utf-8", errors="replace")
                parsed = json.loads(body) if body else {}
                return {
                    "ok": 200 <= int(response.status) < 300,
                    "component": action["component"],
                    "status": int(response.status),
                    "response": parsed,
                }
        except HTTPError as exc:
            return {"ok": False, "component": action["component"], "status": int(exc.code), "error": str(exc)}
        except (URLError, OSError) as exc:
            return {"ok": False, "component": action["component"], "error": str(exc)}

    def _remember(self, ok: bool, reason: str, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        result = {
            "ok": bool(ok),
            "applied": bool(ok),
            "reason": reason,
            "results": results,
            "timestamp": time.time(),
        }
        self._last_apply = dict(result)
        return result


__all__ = ["ExpressionOutputBridge"]
