from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any, Optional

logger = logging.getLogger("autonomy.perception_context")


def _metres(written: Any) -> Optional[float]:
    """A distance the camera model wrote: 1.5 or "1.5", but also "2 m" or "yakın", which count as unknown."""
    try:
        metres = float(written)
    except (TypeError, ValueError):
        return None
    return metres if math.isfinite(metres) else None

_REGIONS = {"left": "mid_left", "ahead": "center", "right": "mid_right"}


class PerceptionContextMixin:
    """Mixin for perception context fusion, visual/audio observation, and sound interrupts."""

    def _get_cache_lock(self) -> threading.RLock:
        lock = getattr(self, "_cache_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._cache_lock = lock
        return lock

    def _get_cached_visual_context(self, max_age_s: Optional[float] = None) -> Any:
        """Share fresh get_visual_context() snapshots across mixins within a short TTL."""
        vcfg = getattr(self, "_vision_cfg", None)
        default_ttl = float(vcfg.get("context_cache_ttl_s", 1.5)) if isinstance(vcfg, dict) else 1.5
        ttl = max(0.0, float(default_ttl if max_age_s is None else max_age_s))
        now = time.time()
        lock = self._get_cache_lock()
        if ttl > 0.0:
            with lock:
                cached = getattr(self, "_visual_ctx_cache", None)
                if isinstance(cached, tuple) and len(cached) == 2:
                    ts, data = cached
                    if now - float(ts) <= ttl:
                        return data
        if not hasattr(self.client, "get_visual_context"):
            return None
        resp = self.client.get_visual_context()
        if isinstance(resp, dict):
            with lock:
                self._visual_ctx_cache = (now, resp)
        return resp

    def _get_cached_person_memory(self, name: str, max_age_s: Optional[float] = None) -> Any:
        """Cache get_person_memory(name) per tick/short TTL to avoid repeated HTTP lookups."""
        key = str(name or "").strip()
        if not key or not hasattr(self.client, "get_person_memory"):
            return None
        vcfg = getattr(self, "_vision_cfg", None)
        default_ttl = float(vcfg.get("person_memory_cache_ttl_s", 10.0)) if isinstance(vcfg, dict) else 10.0
        ttl = max(0.0, float(default_ttl if max_age_s is None else max_age_s))
        now = time.time()
        lock = self._get_cache_lock()
        cache = getattr(self, "_person_mem_cache", None)
        if not isinstance(cache, dict):
            cache = {}
            self._person_mem_cache = cache
        if ttl > 0.0:
            with lock:
                entry = cache.get(key)
                if isinstance(entry, tuple) and len(entry) == 2 and (now - float(entry[0])) <= ttl:
                    return entry[1]
        record = self.client.get_person_memory(key)
        with lock:
            cache[key] = (now, record)
            if len(cache) > 64:
                oldest = sorted(cache.items(), key=lambda kv: float(kv[1][0]))[:16]
                for old_k, _ in oldest:
                    cache.pop(old_k, None)
        return record

    def get_canonical_perception_context(self, base: object = None) -> dict:
        """Merge current vision/audio state into one status-only autonomy context."""
        from modules.autonomy.services.vision_context_to_autonomy import build_autonomy_vision_signal

        base_context = dict(base) if isinstance(base, dict) else {}
        vision = (
            self.state.get("vision_context_needs", {})
            if isinstance(getattr(self, "state", None), dict)
            else {}
        )
        vision = dict(vision) if isinstance(vision, dict) else {}
        audio = (
            self.state.get("audio_event", {})
            if isinstance(getattr(self, "state", None), dict)
            else {}
        )
        audio = dict(audio) if isinstance(audio, dict) else {}
        signal = build_autonomy_vision_signal(vision, now=time.time())
        confidence_values = []
        for value in (
            base_context.get("confidence"),
            signal.get("confidence"),
            vision.get("confidence"),
            audio.get("confidence"),
        ):
            try:
                confidence_values.append(float(value))
            except (TypeError, ValueError):
                pass
        confidence = min(confidence_values) if confidence_values else 0.0
        timestamp = float(vision.get("timestamp", 0.0) or 0.0)
        now = time.time()
        context = dict(base_context)
        context.update({
            "schema": "sentrybot.perception_context.v1",
            "timestamp": timestamp or now,
            "age_s": max(0.0, now - timestamp) if timestamp else None,
            "confidence": confidence,
            "vision_confidence": signal.get("confidence"),
            "audio_confidence": audio.get("confidence"),
            "owner_present": bool(vision.get("owner_present", base_context.get("owner_present", False))),
            "guest_present": bool(vision.get("guest_present", base_context.get("guest_present", False))),
            "new_object": bool(vision.get("new_object", False)),
            "scene_change": bool(vision.get("scene_change", vision.get("new_object", False))),
            "zone": vision.get("zone", base_context.get("zone")),
            "people": vision.get("people", []),
            "audio_event": audio.get("event", audio.get("type")),
            "vision_signal": signal,
        })
        return context

    def _place_people(self, people: list) -> None:
        """Tell the scene register and a waiting behaviour plan who is where."""
        scene_reg = getattr(self, "scene_register", None)
        for person in people if scene_reg is not None else []:
            scene_reg.update_person(
                person_id=str(person.get("name") or person.get("person_id") or person.get("id") or "person"),
                region=_REGIONS.get(str(person.get("side") or "")),
                distance_m=_metres(person.get("distance_m") or person.get("distance")),
            )
        composer = getattr(self, "behavior_composer", None)
        if composer is not None and people:
            composer.check_wake_condition("person_entered", {"count": len(people)})

    def _feed_needs_with_sight(self, ctx: dict, people: list, now: float, changed: bool) -> None:
        """What the camera sees has to reach the part that chooses goals."""
        new_for_s = float(self._vision_cfg.get("scene_new_for_s", 20.0))
        is_new = now - float(self.state.get("scene_changed_at", 0.0) or 0.0) < new_for_s
        seen = {
            "summary": ctx.get("summary"),
            "objects": ctx.get("objects"),
            "hazards": self.state.get("scene_hazards"),
            "people": people,
            "person_seen": bool(people),
            "owner_present": self._owner_seen_recently() if self.owner_cfg.get("enabled") else False,
            "new_object": is_new,
            "scene_stable": not is_new,
            "confidence": ctx.get("confidence", 0.65),
        }
        if changed:
            self.observe_vision_context_for_needs(seen, source="camera")
        else:
            self.state["vision_context_needs"] = self.vision_context_needs_bridge.observe(seen, source="camera")

    def handle_sound_interrupt(self, payload: Optional[dict] = None) -> dict:
        try:
            body = payload if isinstance(payload, dict) else {}
            event_type = str(body.get("event_type") or body.get("reason") or "sound").strip().lower()
            is_sound = bool(
                body.get("sound")
                or body.get("wakeword")
                or body.get("speech")
                or event_type in {"sound", "wakeword", "speech", "voice"}
            )
            if not is_sound:
                return {"ok": True, "available": True, "handled": False, "reason": "not_sound_interrupt"}

            scene_reg = getattr(self, "scene_register", None)
            if scene_reg is not None and hasattr(scene_reg, "update_sound_event"):
                doa = body.get("direction_deg") or body.get("direction") or body.get("doa")
                if doa is not None:
                    try:
                        scene_reg.update_sound_event(direction_deg=float(doa), salience=1.0)
                    except Exception:
                        pass

            composer = getattr(self, "behavior_composer", None)
            if composer is not None and hasattr(composer, "check_wake_condition"):
                composer.check_wake_condition("sound", body)

            actions = []
            try:
                actions.append({
                    "type": "expression",
                    "result": self.client.set_expression_event("sound.interrupt", {"source": event_type, "payload": body}),
                })
            except Exception as exc:
                actions.append({"type": "expression", "ok": False, "error": str(exc)})
            try:
                actions.append({
                    "type": "liveliness",
                    "result": self.client.set_liveliness(True, mode="alert", amplitude_deg=6, period_ms=1800),
                })
            except Exception as exc:
                actions.append({"type": "liveliness", "ok": False, "error": str(exc)})
            try:
                actions.append({"type": "head", "result": self.client.move_head(90, 86)})
            except Exception as exc:
                actions.append({"type": "head", "ok": False, "error": str(exc)})
            try:
                actions.append({
                    "type": "camera_target",
                    "result": self.client._post(
                        "camera", "/tracking/select", {"label": "person", "strategy": "center"}, timeout_s=1.0
                    ),
                })
            except Exception as exc:
                actions.append({"type": "camera_target", "ok": False, "error": str(exc)})
            try:
                if hasattr(self, "observe_world_memory"):
                    self.observe_world_memory(
                        {
                            "kind": "episode",
                            "name": "sound_interrupt",
                            "summary": "Sound interrupted resting or idle behavior; robot woke and looked for the source.",
                            "confidence": 0.7,
                            "salience": 0.7,
                            "tags": ["sound", "interrupt", "wake"],
                            "details": body,
                        },
                        source="audio_interrupt",
                    )
            except Exception:
                pass
            result = {
                "ok": True,
                "available": True,
                "handled": True,
                "timestamp": time.time(),
                "event_type": event_type,
                "actions": actions,
            }
            self.state["sound_interrupt"] = result
            hist = list(self.state.get("sound_interrupt_history") or [])
            hist.append({"timestamp": result["timestamp"], "event_type": event_type, "handled": True})
            self.state["sound_interrupt_history"] = hist[-20:]
            return result
        except Exception as exc:
            return {"ok": False, "available": False, "handled": False, "error": str(exc)}

    def get_sound_interrupt_snapshot(self) -> dict:
        data = self.state.get("sound_interrupt") if isinstance(self.state.get("sound_interrupt"), dict) else {}
        if not data:
            data = {"ok": True, "available": False, "reason": "never_interrupted"}
        out = dict(data)
        out["history"] = list(self.state.get("sound_interrupt_history") or [])[-10:]
        return out

    def observe_vision_context_for_needs(self, payload: Optional[dict] = None, source: str = "api") -> dict:
        try:
            if not hasattr(self, "vision_context_needs_bridge"):
                return {"ok": False, "available": False, "reason": "vision_context_bridge_missing"}
            result = self.vision_context_needs_bridge.observe(payload or {}, source=source)
            self.state["vision_context_needs"] = result
            history = list(self.state.get("vision_context_history") or [])
            history.append({
                "timestamp": result.get("timestamp"),
                "reason": result.get("reason"),
                "summary": result.get("summary", ""),
                "new_object": result.get("new_object", False),
                "owner_present": result.get("owner_present", False),
                "no_person": result.get("no_person", False),
                "hazards": result.get("hazards", []),
            })
            self.state["vision_context_history"] = history[-20:]
            try:
                if hasattr(self, "observe_context_world_memory"):
                    result["memory_autowrite"] = self.observe_context_world_memory("vision", result)
            except Exception:
                pass
            try:
                self.client.push_interaction_event("vision.context", {
                    "reason": result.get("reason"),
                    "summary": result.get("summary", ""),
                    "new_object": result.get("new_object", False),
                    "owner_present": result.get("owner_present", False),
                    "no_person": result.get("no_person", False),
                })
            except Exception:
                pass
            return result
        except Exception as exc:
            return {"ok": False, "available": False, "error": str(exc)}

    def observe_audio_event_for_needs(self, payload: Optional[dict] = None, source: str = "api") -> dict:
        try:
            if not hasattr(self, "audio_event_needs_bridge"):
                return {"ok": False, "available": False, "reason": "audio_event_bridge_missing"}
            result = self.audio_event_needs_bridge.observe(payload or {}, source=source)
            self.state["audio_event_needs"] = result
            history = list(self.state.get("audio_event_history") or [])
            history.append({
                "timestamp": result.get("timestamp"),
                "reason": result.get("reason"),
                "event_type": result.get("event_type", ""),
                "wakeword": result.get("wakeword", False),
                "speech": result.get("speech", False),
                "sound": result.get("sound", False),
                "silence": result.get("silence", False),
                "loud": result.get("loud", False),
            })
            self.state["audio_event_history"] = history[-20:]
            try:
                if hasattr(self, "observe_context_world_memory"):
                    result["memory_autowrite"] = self.observe_context_world_memory("audio", result)
            except Exception:
                pass
            try:
                self.client.push_interaction_event("audio.context", {
                    "reason": result.get("reason"),
                    "event_type": result.get("event_type", ""),
                    "wakeword": result.get("wakeword", False),
                    "speech": result.get("speech", False),
                    "sound": result.get("sound", False),
                    "silence": result.get("silence", False),
                    "loud": result.get("loud", False),
                })
            except Exception:
                pass
            try:
                if result.get("sound") or result.get("wakeword") or result.get("speech") or result.get("loud"):
                    result["sound_interrupt"] = self.handle_sound_interrupt(result)
            except Exception:
                pass
            return result
        except Exception as exc:
            return {"ok": False, "available": False, "error": str(exc)}

    def get_audio_event_needs_snapshot(self) -> dict:
        try:
            current = self.state.get("audio_event_needs")
            if isinstance(current, dict) and current:
                data = dict(current)
            elif hasattr(self, "audio_event_needs_bridge"):
                data = self.audio_event_needs_bridge.status()
            else:
                data = {"ok": False, "available": False, "reason": "audio_event_bridge_missing"}
            data["history"] = list(self.state.get("audio_event_history") or [])[-10:]
            return data
        except Exception as exc:
            return {"ok": False, "available": False, "error": str(exc)}

    def get_vision_context_needs_snapshot(self) -> dict:
        try:
            current = self.state.get("vision_context_needs")
            if isinstance(current, dict) and current:
                data = dict(current)
            elif hasattr(self, "vision_context_needs_bridge"):
                data = self.vision_context_needs_bridge.status()
            else:
                data = {"ok": False, "available": False, "reason": "vision_context_bridge_missing"}
            data["history"] = list(self.state.get("vision_context_history") or [])[-10:]
            return data
        except Exception as exc:
            return {"ok": False, "available": False, "error": str(exc)}

    def _current_vision_snapshot(self) -> dict:
        out = {}
        try:
            tracks = self.client._get("camera", "/tracking/tracks", timeout_s=0.8)
            if isinstance(tracks, dict):
                out["tracks"] = tracks.get("tracks") if isinstance(tracks.get("tracks"), list) else tracks.get("items", [])
                out["target"] = tracks.get("target")
        except Exception:
            pass
        try:
            ctx = self.state.get("vision_context_needs")
            if isinstance(ctx, dict):
                out.update({k: v for k, v in ctx.items() if k not in out})
        except Exception:
            pass
        return out
