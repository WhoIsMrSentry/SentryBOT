from __future__ import annotations
OLED_FACE_SERVICE_COMPATIBILITY_CONTRACT = True
OLED_FACE_SERVICE_ROLE = "gateway_runtime_oled_face_compatibility_service"


from contextlib import asynccontextmanager
import logging
import threading
from threading import Event, Lock, Thread
import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI

from .config_loader import load_config
from .services.mapper import FaceMapper, OledAction
from .services.face_renderer import FaceRenderer
from .services.face_coordinator import FaceCoordinator
from .services.idle_ambient import IdleAmbientPlayer
from .services.legacy_map import resolve_mood
from .api.router import get_router

logger = logging.getLogger("oled_faces.service")


class xOledFacesService:
    def __init__(
        self,
        state_store: Any = None,
        config_overrides: Optional[Dict[str, Any]] = None,
        expression_arbiter: Any = None,
        cfg: Optional[Dict[str, Any]] = None,
    ):
        if cfg is not None:
            if config_overrides:
                from modules.common.config_loader import _deep_update
                from .services.catalog_registry import expand_config

                self.cfg = expand_config(_deep_update(dict(cfg), config_overrides))
            else:
                self.cfg = dict(cfg)
        else:
            self.cfg = load_config(overrides=config_overrides)
        self.state_store = state_store
        self._expression_arbiter = expression_arbiter
        self.mapper = FaceMapper(self.cfg)
        self.coordinator = FaceCoordinator(self.mapper, self.cfg)
        self._ambient = IdleAmbientPlayer(self.cfg)
        display_cfg = self.cfg.get("display") if isinstance(self.cfg.get("display"), dict) else {}
        self.display = FaceRenderer(display_cfg)

        self._stop = Event()
        self._thread: Optional[Thread] = None
        self._last_operational: Optional[str] = None
        self._last_emotions: Optional[List[str]] = None
        self._last_sent: Optional[tuple[str, str]] = None
        self._last_apply_ts: float = 0.0
        self._active_hold_until: float = 0.0
        self._active_priority: int = 0
        self._last_event_ts: Dict[str, float] = {}
        self._last_mode: str = ""
        self._manual_clear_on_expire: bool = False
        self._last_widget_battery: str = ""
        self._apply_lock = Lock()

    def _read_state_snapshot(self) -> Dict[str, Any]:
        if self.state_store is None or not hasattr(self.state_store, "get"):
            return {}
        try:
            state = self.state_store.get(deep=False)
        except TypeError:
            state = self.state_store.get()
        return state if isinstance(state, dict) else {}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.display.begin()
        self._apply(self._boot_action(), priority=80, force=True)
        self._thread = threading.Thread(target=self._loop, name="oled-faces", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.0)
        self.display.close()

    def status(self) -> Dict[str, Any]:
        display_st = self.display.status()
        has_display = bool(display_st.get("ok", False))
        enabled = bool(self.cfg.get("enabled", True))
        return {
            "ok": bool(enabled and has_display),
            "enabled": enabled,
            "has_display": has_display,
            "has_state_store": self.state_store is not None,
            "last_sent": self._last_sent,
            "session_active": self.coordinator.session_active(),
            "listen_session_active": self.coordinator.listen_session_active(),
            "speak_session_active": self.coordinator.speak_session_active(),
            "display": display_st,
            "catalog": {
                "bitmaps": self.mapper.catalog_bitmaps,
                "animations": self.mapper.catalog_animations,
            },
        }

    def frame_snapshot(self, *, include_pixels: bool = True) -> Dict[str, Any]:
        """Return live OLED face state plus optional packed 1-bit pixel buffer."""
        import base64

        drv = getattr(self.display, "_driver", None)
        eng = getattr(self.display, "_engine", None)
        st = self.display.status() if hasattr(self.display, "status") else {}
        mood, activity, vibe, subtitle = "neutral", "idle", None, ""
        if eng is not None and hasattr(eng, "_lock"):
            with eng._lock:
                mood = str(getattr(eng, "mood", "neutral") or "neutral")
                activity = str(getattr(eng, "_activity", None) or "idle")
                vibe = getattr(eng, "_vibe", None)
                sub_txt = getattr(eng, "_subtitle_text", None)
                sub_exp = float(getattr(eng, "_subtitle_expiry", 0.0) or 0.0)
                subtitle = str(sub_txt) if (sub_txt and time.monotonic() < sub_exp) else ""
        frame_b64 = ""
        if include_pixels and drv is not None and hasattr(drv, "frame_bytes"):
            try:
                raw = drv.frame_bytes()
                if raw and any(raw):
                    frame_b64 = base64.b64encode(raw).decode("ascii")
            except Exception:
                frame_b64 = ""
        return {
            "ok": bool(self.cfg.get("enabled", True)),
            "has_display": bool(st.get("ok", False)),
            "width": int(getattr(drv, "width", 128) or 128),
            "height": int(getattr(drv, "height", 64) or 64),
            "mood": mood,
            "activity": activity,
            "vibe": vibe,
            "subtitle": subtitle,
            "asked": self._asked_for(),
            "dimmed": bool(st.get("dimmed", False)),
            "sleeping": bool(st.get("sleeping", False)),
            "last_sent": list(self._last_sent) if self._last_sent else None,
            "frame_b64": frame_b64,
        }

    def _asked_for(self) -> Optional[Dict[str, Any]]:
        asked = self.display.asked()
        if asked is None:
            return None
        return {"left": asked.eyes[0], "right": asked.eyes[1]} if asked.eyes else {"picture": True}

    def order(self, *, eyes: Optional[Tuple[str, str]] = None, picture: str = "") -> Dict[str, Any]:
        """A person wants these moods in the left and the right eye, or this drawing; neither: the robot's own face again."""
        if not self.cfg.get("enabled", True):
            return {"ok": False, "error": "display is switched off"}
        from .services.eyes.moods import MOODS
        from .services.face_pictures import unpack

        if eyes is not None and not set(eyes) <= set(MOODS):
            return {"ok": False, "error": "unknown face"}
        try:
            drawing = unpack(picture) if picture else None
        except ValueError:
            return {"ok": False, "error": "not a picture of this display"}
        stays_s = float(self.cfg.get("order_stays_s", 1800.0))
        ok = self.display.show_order(eyes=eyes, picture=drawing, stays_s=stays_s)
        return {"ok": ok, "error": None if ok else "engine not started", "asked": self._asked_for()}

    def on_interaction_event(self, event_type: str, data: Optional[Dict[str, Any]] = None) -> None:
        if not self.cfg.get("enabled", True):
            return
        key = str(event_type or "").strip().lower()
        # STT transcription text display/clear on OLED face (do not overwrite face mood)
        if key in {"speech.final", "speech.transcription", "stt.final", "speech.text"}:
            txt = (data or {}).get("text", "") if isinstance(data, dict) else str(data or "")
            dur = float((data or {}).get("duration_s", 4.5)) if isinstance(data, dict) else 4.5
            eng = getattr(self.display, "_engine", None)
            if eng is not None:
                eng.set_stt_text(str(txt or ""), duration_s=dur)
                drv = getattr(self.display, "_driver", None)
                if str(txt or "").strip() and drv is not None and hasattr(drv, "notify_activity"):
                    drv.notify_activity()
            return
        if self._event_rate_limited(event_type):
            return
        action = self.mapper.from_interaction_event(event_type)
        pri = self._priority_for(source="event", event_type=event_type, action=action)
        baseline = self._baseline_from_store() if key in {"speech.end", "speech.listen.end"} else None
        decision = self.coordinator.on_event(event_type, action, pri, baseline=baseline)
        if decision.apply:
            self._apply(decision.action, priority=decision.priority)

    def look_at(self, x: float, y: float, hold_s: float) -> None:
        """Eyes toward somebody: the soft gaze of the vision module calls this."""
        if self.cfg.get("enabled", True):
            self.display.look_at(x, y, hold_s)

    def on_gesture_event(self, event_type: str, _data: Optional[Dict[str, Any]] = None) -> None:
        """Gestures among the interaction events; moods arrive over the expression service already."""
        if not self.cfg.get("enabled", True):
            return
        if str(event_type).startswith("power."):  # the expression service has no mood for the battery
            self.on_interaction_event(event_type)
            return
        action = self.mapper.from_interaction_event(event_type)
        if action.mode == "gesture" and not self._event_rate_limited(event_type):
            self.display.play_gesture(action.name)

    def apply_manual(
        self,
        mode: str,
        name: str,
        duration_s: Optional[float] = None,
        loop: Optional[bool] = None,
    ) -> Dict[str, Any]:
        action = OledAction(mode=str(mode), name=str(name))
        ok = self._apply(action, priority=100, force=True, duration_s=duration_s, loop=loop)
        out: Dict[str, Any] = {"ok": ok, "mode": action.mode, "name": action.name}
        if duration_s is not None:
            out["duration_s"] = float(duration_s)
        if loop is not None:
            out["loop"] = bool(loop)
        return out

    def _loop(self) -> None:
        interval_s = float(self.cfg.get("poll_interval_s", 0.7))
        while not self._stop.is_set():
            try:
                self._maybe_clear_activity()
                self._enforce_session_activity()
                self._maybe_idle_ambient()
                self._sync_from_state_store()
            except Exception as exc:
                # A single failed iteration must never freeze the face (R32).
                logger.debug("oled_faces loop iteration failed: %s", exc)
            time.sleep(max(0.05, interval_s))

    def _enforce_session_activity(self) -> None:
        now = time.monotonic()
        if self.coordinator.listen_session_active():
            self.display.pin_activity("listening")
            want = OledAction(mode="animation", name="listening")
            if self._last_sent == (want.mode, want.name):
                return
            if now < self._active_hold_until and self._active_priority > 78:
                return
            self._apply(want, priority=78, force=False)
            return
        if self.coordinator.speak_session_active():
            self.display.pin_activity("thinking")
            want = OledAction(mode="animation", name="thinking")
            if self._last_sent == (want.mode, want.name):
                return
            if now < self._active_hold_until and self._active_priority > 74:
                return
            self._apply(want, priority=74, force=False)
            return
        self.display.pin_activity(None)

    def _maybe_idle_ambient(self) -> None:
        now = time.monotonic()
        blocked = self.coordinator.session_active()
        if not blocked and now < self._active_hold_until and self._active_priority > self._ambient.priority:
            blocked = True
        action = self._ambient.maybe_action(blocked=blocked)
        if action is not None:
            self._apply(action, priority=self._ambient.priority)

    def _maybe_clear_activity(self) -> None:
        now = time.monotonic()
        if self._last_mode != "animation" and not self._manual_clear_on_expire:
            return
        if not self.coordinator.should_clear_activity(now, self._active_hold_until):
            return
        self.display.stop_loops()
        self._last_mode = ""
        self._manual_clear_on_expire = False

    def _sync_from_state_store(self) -> None:
        if self.state_store is None or not hasattr(self.state_store, "get"):
            return
        try:
            state = self._read_state_snapshot()
        except Exception:
            return

        operational = str(state.get("operational", "idle")).strip().lower()
        emotions = [str(x).strip().lower() for x in (state.get("emotions") or []) if str(x).strip()]
        self._maybe_feed_widgets(state)

        op_changed = operational != self._last_operational
        emo_changed = emotions != self._last_emotions

        decision = self.coordinator.from_state(
            operational,
            emotions,
            op_changed=op_changed,
            emo_changed=emo_changed,
        )
        if self._last_operational is None or op_changed:
            self._last_operational = operational
        if self._last_emotions is None or emo_changed:
            self._last_emotions = list(emotions)

        if decision is None or not decision.apply:
            return
        event_key = operational if decision.source == "state" else f"emotion:{emotions[0]}" if emotions else operational
        pri = self._priority_for(source=decision.source, event_type=event_key, action=decision.action)
        self._apply(decision.action, priority=pri)

    def _maybe_feed_widgets(self, state: Dict[str, Any]) -> None:
        """Mirror the battery level the robot board measured onto the top status strip."""
        pct = state.get("battery_percent")
        txt = f"{int(max(0.0, min(pct, 100.0)))}%" if pct is not None else ""
        if txt == self._last_widget_battery:
            return
        self._last_widget_battery = txt
        try:
            if self.display._engine is not None:
                self.display._engine.set_widget("battery", txt)
        except Exception:
            pass

    def _baseline_from_store(self) -> Optional[OledAction]:
        if self.state_store is None or not hasattr(self.state_store, "get"):
            return None
        try:
            state = self._read_state_snapshot()
        except Exception:
            return None
        emotions = [str(x).strip().lower() for x in (state.get("emotions") or []) if str(x).strip()]
        if emotions:
            return self.mapper.from_emotions(emotions)
        idle = str(self.cfg.get("idle_bitmap", "normal"))
        return OledAction(mode="bitmap", name=idle)

    def _boot_action(self) -> OledAction:
        boot_mode = str(self.cfg.get("boot", {}).get("mode", "logo"))
        boot_name = str(self.cfg.get("boot", {}).get("name", "logo"))
        return OledAction(mode=boot_mode, name=boot_name)

    def _event_rate_limited(self, event_type: str) -> bool:
        now = time.monotonic()
        cooldown_s = float(self.cfg.get("event_cooldown_s", 0.8))
        key = str(event_type or "").strip().lower()
        if not key:
            return False
        if key.startswith("emotion:"):
            cooldown_s = float(self.cfg.get("emotion_hold_s", 2.5))
        last = float(self._last_event_ts.get(key, 0.0))
        if now - last < max(0.05, cooldown_s):
            return True
        self._last_event_ts[key] = now
        return False

    def _priority_for(self, source: str, event_type: str, action: OledAction) -> int:
        key = str(event_type or "").strip().lower()
        pri_map = self.cfg.get("priority_map", {}) if isinstance(self.cfg.get("priority_map"), dict) else {}
        if key in pri_map:
            try:
                return int(pri_map.get(key))
            except Exception:
                pass
        mode = str(action.mode or "").strip().lower()
        if source == "event":
            if "error" in key or "warning" in key or "owner.locked" in key:
                return 90
            if mode == "animation":
                return 70
            return 65
        if source == "emotion":
            if "fear" in key or "angry" in key or "furious" in key:
                return 85
            return 60
        if source == "state":
            return 40 if mode == "bitmap" else 50
        return 50

    def _release_oled_lease(self) -> None:
        if self._expression_arbiter is None:
            return
        try:
            if hasattr(self._expression_arbiter, "release"):
                self._expression_arbiter.release("oled_faces")
        except Exception as exc:
            logger.debug("oled_faces lease release failed: %s", exc)

    def _apply(
        self,
        action: OledAction,
        priority: int = 50,
        force: bool = False,
        duration_s: Optional[float] = None,
        loop: Optional[bool] = None,
    ) -> bool:
        if not bool(self.cfg.get("enabled", True)):
            return False
        with self._apply_lock:
            now = time.monotonic()
            mode = action.mode.strip().lower()
            name = action.name.strip().lower()
            sent_key = (mode, name)

            min_interval = float(self.cfg.get("min_switch_interval_s", 0.45))
            if not force and sent_key != self._last_sent and (now - self._last_apply_ts) < max(0.03, min_interval):
                return False

            if not force and now < self._active_hold_until and priority < self._active_priority and sent_key != self._last_sent:
                return False

            if sent_key == self._last_sent and mode not in ("animation", "vibe") and not (force and mode == "gesture"):
                return True
            if duration_s is not None:
                ttl_s = max(0.2, float(duration_s))
            elif mode in ("animation", "vibe"):
                ttl_s = max(1.0, float(self.cfg.get("listen_session_hold_s", 120.0))) if (
                    self.coordinator.listen_session_active() or self.coordinator.speak_session_active()
                ) else max(0.5, float(self.cfg.get("animation_hold_s", 1.2)))
            else:
                ttl_s = max(0.5, float(self.cfg.get("bitmap_hold_s", 0.25)))
            claimed = False
            if self._expression_arbiter is not None:
                try:
                    from modules.common.led_write_policy import to_canonical_priority

                    if not self._expression_arbiter.claim_oled(
                        "oled_faces",
                        force=bool(force),
                        priority=to_canonical_priority(priority),
                        ttl_s=ttl_s,
                    ):
                        return False
                    claimed = True
                except Exception as exc:
                    logger.warning("oled_faces claim_oled failed (denying write): %s", exc)
                    return False
            try:
                ok = self.display.apply(mode, name)
                if not ok:
                    if claimed:
                        self._release_oled_lease()
                    return False
                self._last_sent = sent_key
                self._last_apply_ts = now
                self._active_priority = int(priority)
                self._last_mode = mode
                if duration_s is not None:
                    self._active_hold_until = now + max(0.2, float(duration_s))
                    self._manual_clear_on_expire = (loop is not True) and (mode in ("animation", "vibe"))
                elif mode in ("animation", "vibe"):
                    hold_s = float(self.cfg.get("animation_hold_s", 1.2))
                    if self.coordinator.listen_session_active() or self.coordinator.speak_session_active():
                        hold_s = max(hold_s, float(self.cfg.get("listen_session_hold_s", 120.0)))
                    self._active_hold_until = now + max(0.2, hold_s)
                    self._manual_clear_on_expire = (loop is False)
                else:
                    self._active_hold_until = now + max(0.05, float(self.cfg.get("bitmap_hold_s", 0.25)))
                    self._manual_clear_on_expire = False
                if mode == "bitmap":
                    self.coordinator.note_applied_mood(resolve_mood(name))
                return True
            except Exception as exc:
                logger.warning("oled_faces apply failed: %s", exc)
                if claimed:
                    self._release_oled_lease()
                return False


def create_app(config_path: str | None = None) -> FastAPI:
    cfg = load_config(config_path)
    svc = xOledFacesService(cfg=cfg)
    
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        svc.start()
        yield
        svc.stop()

    app = FastAPI(title="OLED Faces Service", lifespan=lifespan)
    app.include_router(get_router(svc))
    return app


if __name__ == "__main__":
    import uvicorn

    cfg = load_config(None)
    uvicorn.run(create_app(), host=str(cfg.get("server", {}).get("host", "0.0.0.0")), port=int(cfg.get("server", {}).get("port", 8102)))
