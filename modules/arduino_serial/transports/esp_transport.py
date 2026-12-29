from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, Optional, Tuple

try:
    import requests
except Exception:
    requests = None


def resolve_esp_api_key(cfg: Dict[str, Any]) -> str:
    """BRIDGE_AUTH_TOKEN for the ESP HTTP bridge: env var named by esp_api_key_env (preferred) or esp_api_key."""
    env_name = str(cfg.get("esp_api_key_env") or "SENTRYBOT_ESP_API_KEY").strip()
    key = os.getenv(env_name, "").strip() if env_name else ""
    return key or str(cfg.get("esp_api_key") or "").strip()


def _is_stop(payload: Optional[Dict[str, Any]]) -> bool:
    """Stopping must be tried even while the failure pause holds everything else back."""
    cmd = (payload or {}).get("cmd")
    return cmd == "estop" or (cmd == "drive" and not payload.get("value") and not payload.get("turn"))


class EspTransportMixin:
    """ESP-Link HTTP transport methods for Arduino service."""

    _logger: logging.Logger
    _esp_base_url: str
    _esp_request_path: str
    _esp_send_path: str
    _esp_health_path: str
    _esp_state_path: str
    _esp_timeout: float
    _esp_connect_timeout: float
    _esp_fail_streak: int
    _esp_paused_until: float
    _esp_pause_after: int
    _esp_pause_sec: float
    _esp_pause_logged: bool
    _esp_http: Any
    _esp_lock: threading.RLock
    _metrics: Dict[str, int]
    cfg: Dict[str, Any]
    _resolve_request_timeout: Callable[[Optional[float]], float]
    _execute_with_retries: Callable[[Callable[[int], Any]], Any]
    _response_matches_request: Callable[[Dict[str, Any], Optional[int]], bool]
    _inc_metric: Callable[[str, int], None]
    _refresh_estop_if_due: Callable[[float, float], float]
    estop_state: Any

    def _get_esp_lock(self) -> threading.RLock:
        lock = getattr(self, "_esp_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._esp_lock = lock
        return lock

    def _esp_url(self, path: str) -> str:
        p = str(path or "").strip()
        if not p.startswith("/"):
            p = "/" + p
        return f"{self._esp_base_url}{p}"

    # How the line is doing. These never take the lock: whoever waits for a missing board holds it for seconds, and the
    # picture of the web page, which asks ten times a second, stood still for as long.

    def _esp_is_paused(self) -> bool:
        return time.monotonic() < self._esp_paused_until

    def _esp_note_failure(self, exc: Exception) -> None:
        self._esp_fail_streak += 1
        if self._esp_fail_streak < self._esp_pause_after:
            return
        self._esp_paused_until = time.monotonic() + self._esp_pause_sec
        if not self._esp_pause_logged:
            self._logger.warning(
                "ESP bridge unreachable after %d failures (%s); pausing HTTP for %.0fs",
                self._esp_fail_streak,
                exc.__class__.__name__,
                self._esp_pause_sec,
            )
            self._esp_pause_logged = True

    def _esp_note_success(self) -> None:
        self._esp_answered = True
        self._esp_fail_streak = 0
        self._esp_paused_until = 0.0
        self._esp_pause_logged = False

    def _esp_auth_kwargs(self) -> Dict[str, Any]:
        # The key goes only into the request header; it is never logged or echoed in errors.
        key = getattr(self, "_esp_api_key", "") or ""
        return {"headers": {"X-API-Key": key}} if key else {}

    def _esp_http_json(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
        params: Optional[Dict[str, Any]] = None,
        connect_timeout: Optional[float] = None,
        bypass_pause: bool = False,
        jumps_the_queue: bool = False,
    ) -> Dict[str, Any]:
        if requests is None and getattr(self, "_esp_http", None) is None:
            raise RuntimeError("requests is required for ESP HTTP transport")
        req_timeout = max(0.05, float(timeout if timeout is not None else self._esp_timeout))
        conn_timeout = max(0.05, float(connect_timeout if connect_timeout is not None else self._esp_connect_timeout))
        url = self._esp_url(path)
        extra = self._esp_auth_kwargs()

        if not bypass_pause:
            self._refuse_while_paused()  # at once: a heartbeat to a missing board may hold the lock for a second
        with self._line(jumps_the_queue) as client:
            if not bypass_pause:
                self._refuse_while_paused()
            try:
                if method.upper() == "GET":
                    resp = client.get(url, params=params, timeout=(conn_timeout, req_timeout), **extra)
                else:
                    resp = client.post(url, json=payload, params=params, timeout=(conn_timeout, req_timeout), **extra)
            except Exception as exc:
                self._esp_note_failure(exc)
                raise

        if resp.status_code != 200:
            err = RuntimeError(f"ESP bridge HTTP {resp.status_code}: {resp.text[:200]}")
            self._esp_note_failure(err)
            raise err
        try:
            data = resp.json()
        except Exception as exc:
            wrapped = RuntimeError(f"ESP bridge returned non-JSON payload: {exc}")
            self._esp_note_failure(wrapped)
            raise wrapped from exc
        if not isinstance(data, dict):
            err = RuntimeError("ESP bridge response must be a JSON object")
            self._esp_note_failure(err)
            raise err
        self._esp_note_success()
        return data

    @contextmanager
    def _line(self, jumps_the_queue: bool) -> Iterator[Any]:
        """One request after the other over one connection; only an emergency stop opens its own when that one is busy."""
        lock = self._get_esp_lock()
        if not lock.acquire(blocking=not (jumps_the_queue and requests is not None)):
            yield requests
            return
        try:
            yield self._esp_http if self._esp_http is not None else requests
        finally:
            lock.release()

    def _refuse_while_paused(self) -> None:
        left = self._esp_paused_until - time.monotonic()
        if left > 0:
            raise RuntimeError(f"ESP bridge paused (unreachable); retry in {int(left)}s")

    def _esp_get(
        self,
        path: str,
        timeout: Optional[float] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self._esp_http_json("GET", path, timeout=timeout, params=params)

    def _esp_post(
        self,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: Optional[float] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        how: Dict[str, Any] = {}
        if _is_stop(payload):
            how = {"bypass_pause": True, "jumps_the_queue": payload.get("cmd") == "estop"}
            if self._esp_is_paused():  # a board that has been silent for a while is asked briefly
                timeout, how["connect_timeout"] = self._esp_brief()
        return self._esp_http_json("POST", path, payload=payload, timeout=timeout, params=params, **how)

    def _esp_brief(self) -> Tuple[float, float]:
        """How long a heartbeat waits for the answer and for the connection."""
        cfg = getattr(self, "cfg", {}) or {}
        return float(cfg.get("esp_heartbeat_timeout_sec", 1.0)), float(cfg.get("esp_heartbeat_connect_timeout_sec", 0.6))

    def _esp_heartbeat(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Heartbeat over HTTP: short timeout, quick retry, never blocked by the failure pause.

        It is the one that finds out: every failure renews the pause, one answer ends it, and nobody else has to wait.
        """
        timeout, conn_timeout = self._esp_brief()
        attempts = 1 + max(0, int((getattr(self, "cfg", {}) or {}).get("esp_heartbeat_retries", 1)))
        last_exc: Optional[Exception] = None
        for _ in range(attempts):
            try:
                return self._esp_http_json(
                    "POST", self._esp_send_path, payload=payload, timeout=timeout,
                    connect_timeout=conn_timeout, bypass_pause=True,
                )
            except Exception as exc:
                last_exc = exc
        raise RuntimeError(f"ESP heartbeat failed: {last_exc.__class__.__name__ if last_exc else 'unknown'}")

    # ---------- ESP events over HTTP (GET /events?since=seq) ----------
    def _start_esp_event_poller(self) -> None:
        cfg = getattr(self, "cfg", {}) or {}
        interval = float(cfg.get("esp_events_poll_sec", 0.5) or 0.0)
        if not bool(getattr(self, "_esp_mode", False)) or interval <= 0.0:
            return
        thread = getattr(self, "_esp_events_thread", None)
        if thread is not None and thread.is_alive():
            return
        self._esp_event_seq = None
        self._esp_events_thread = threading.Thread(
            target=self._esp_events_loop, args=(interval,), name="esp-events", daemon=True
        )
        self._esp_events_thread.start()

    def _esp_events_loop(self, interval: float) -> None:
        stop = getattr(self, "_stop", None)
        estop_due = 0.0
        while stop is None or not stop.is_set():
            try:
                self.poll_esp_events()
            except Exception as exc:
                self._logger.debug("ESP event poll failed: %s", exc)
            estop_due = self._refresh_estop_if_due(time.monotonic(), estop_due)
            if stop is not None and stop.wait(interval):
                break

    def poll_esp_events(self) -> int:
        """Fetch ESP events newer than the last seen seq and feed them to the event handlers."""
        path = str((getattr(self, "cfg", {}) or {}).get("esp_events_path", "/events") or "/events")
        since = getattr(self, "_esp_event_seq", None)
        data = self._esp_get(path, params={"since": int(since or 0)})
        newest = int(data.get("seq", 0) or 0)
        events = data.get("events") if isinstance(data.get("events"), list) else []
        if since is None or newest < int(since):  # first poll or ESP rebooted: do not replay history
            self._esp_event_seq = newest
            self.estop_state.forget()
            return 0
        if data.get("dropped"):
            self.estop_state.forget()
            self._logger.warning("ESP events dropped between polls (since=%s newest=%s)", since, newest)
        delivered = 0
        for item in events:
            event = item.get("event") if isinstance(item, dict) else None
            if isinstance(event, dict) and hasattr(self, "_ingest_message"):
                self._ingest_message(event)
                delivered += 1
        self._esp_event_seq = newest
        return delivered

    def esp_bridge_status(self) -> Dict[str, Any]:
        """Return non-blocking local ESP-Link HTTP bridge state and cooldown remaining."""
        esp_mode = bool(getattr(self, "_esp_mode", False))
        pause_remaining = max(0.0, float(getattr(self, "_esp_paused_until", 0.0) or 0.0) - time.monotonic())
        fail_streak = int(getattr(self, "_esp_fail_streak", 0) or 0)
        # Over HTTP every answer counts, a heartbeat's too; over the cable a message that arrived.
        heard = getattr(self, "_esp_answered", False) if esp_mode else getattr(self, "_metrics", {}).get("rx_count")
        return {
            "ok": bool(pause_remaining <= 0.0),
            "answers": bool(heard) and not fail_streak,
            "enabled": esp_mode,
            "transport_mode": str(getattr(self, "_transport_mode", "unknown") or "unknown"),
            "base_url": str(getattr(self, "_esp_base_url", "") or ""),
            "request_path": str(getattr(self, "_esp_request_path", "/request") or "/request"),
            "send_path": str(getattr(self, "_esp_send_path", "/send") or "/send"),
            "health_path": str(getattr(self, "_esp_health_path", "/healthz") or "/healthz"),
            "state_path": str(getattr(self, "_esp_state_path", "/state") or "/state"),
            "paused": bool(pause_remaining > 0.0),
            "pause_remaining_s": round(pause_remaining, 3),
            "fail_streak": fail_streak,
        }

    def get_esp_state(self, timeout: Optional[float] = None) -> Dict[str, Any]:
        """Fetch live RobotData JSON from ESP32-S3 HTTP `/state` (or serial fallback)."""
        if bool(getattr(self, "_esp_mode", False)):
            state_path = str(getattr(self, "_esp_state_path", "/state") or "/state")
            data = self._esp_get(state_path, timeout=timeout)
            return {"ok": bool(data.get("ok", True)), "transport": "esp_http", "state": data}
        if hasattr(self, "get_state"):
            data = self.get_state()
            return {"ok": bool(isinstance(data, dict) and data.get("ok", True)), "transport": "serial", "state": data}
        return {"ok": False, "transport": "unavailable", "error": "esp_http_not_active", "state": {}}

    def get_esp_health(self, timeout: Optional[float] = None) -> Dict[str, Any]:
        """Fetch ESP32-S3 HTTP `/healthz` diagnostic payload."""
        bridge = self.esp_bridge_status()
        if not bool(getattr(self, "_esp_mode", False)):
            return {"ok": False, "transport": bridge["transport_mode"], "bridge": bridge, "error": "esp_http_not_active"}
        health_path = str(getattr(self, "_esp_health_path", "/healthz") or "/healthz")
        data = self._esp_get(health_path, timeout=timeout)
        return {"ok": bool(data.get("ok", True)), "transport": "esp_http", "bridge": bridge, "health": data}

    def _request_locked_esp(
        self, obj: Dict[str, Any], timeout: Optional[float] = None
    ) -> Dict[str, Any]:
        eff_timeout = self._resolve_request_timeout(timeout)
        try:
            want_seq = int(obj["seq"]) if obj.get("seq") is not None else None
        except (TypeError, ValueError):
            want_seq = None

        def _once(_attempt: int) -> Dict[str, Any]:
            data = self._esp_post(
                self._esp_request_path,
                payload=obj,
                timeout=eff_timeout,
                params={"timeout": eff_timeout},
            )
            if hasattr(self, "_inc_metric"):
                self._inc_metric("tx_count", 1)
            else:
                self._metrics["tx_count"] += 1
            resp = data.get("resp") if isinstance(data, dict) and "resp" in data else data
            if not isinstance(resp, dict):
                raise RuntimeError("ESP bridge response missing 'resp' object")
            if not self._response_matches_request(resp, want_seq):
                raise RuntimeError(f"ESP bridge seq mismatch (wanted={want_seq}, got={resp})")
            if hasattr(self, "_ingest_message"):
                self._ingest_message(resp)
            return resp

        return self._execute_with_retries(_once)
