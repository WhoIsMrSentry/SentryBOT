"""Scene orchestration helpers for coordinated multi-modal behaviors."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict

from ..brain_lanes import offload
from .animations import head_pose

logger = logging.getLogger("autonomy.scenes")


class SceneMixin:
    """Runs small action timelines combining light/motion/speech."""

    def _get_scene_def(self, scene_name: str) -> Dict[str, Any] | None:
        scenes = self.config.get("scenes", {}) if isinstance(self.config, dict) else {}
        if not isinstance(scenes, dict):
            return None
        raw = scenes.get(scene_name)
        if isinstance(raw, dict):
            return raw
        return None

    def _run_scene(self, scene_name: str, context: Dict[str, Any] | None = None) -> bool:
        """Start a scene; True when it exists. A living brain plays its scenes one after another."""
        scene = self._get_scene_def(scene_name)
        if not scene:
            return False

        steps = scene.get("steps", [])
        if not isinstance(steps, list) or not steps:
            return False

        lanes_cfg = self.config.get("lanes", {}) if isinstance(self.config.get("lanes"), dict) else {}
        max_age_s = float(lanes_cfg.get("scene_max_age_s", 6.0))
        offload(self, "body", self._play_scene, steps, dict(context or {}), key=f"scene:{scene_name}", max_age_s=max_age_s)
        return True

    def _play_scene(self, steps: list, ctx: Dict[str, Any]) -> None:
        for step in steps:
            if not isinstance(step, dict):
                continue
            typ = str(step.get("type", "")).strip().lower()
            if not typ:
                continue
            try:
                self._run_scene_step(typ, step, ctx)
            except Exception as exc:  # pragma: no cover - best effort scene
                logger.debug("Scene step failed (%s): %s", typ, exc)

    def _scene_event(self, step, context):
        event_type = str(step.get("name", "")).strip()
        if event_type:
            self.client.push_interaction_event(event_type, dict(context))

    def _scene_effect(self, step, context):
        name = str(step.get("name", "COMET"))
        duration_ms = int(step.get("duration_ms", 700))
        force = bool(step.get("force", False))
        self.client.set_interaction_effect(name=name, duration_ms=duration_ms, force=force)

    def _scene_effect_burst(self, step, context):
        name = str(step.get("name", "COMET"))
        duration_ms = int(step.get("duration_ms", 220))
        count = max(1, int(step.get("count", 2)))
        interval_ms = max(0, int(step.get("interval_ms", 80)))
        force = bool(step.get("force", False))
        for idx in range(count):
            if getattr(self, "running", True) is False:
                return
            self.client.set_interaction_effect(name=name, duration_ms=duration_ms, force=force)
            if idx < count - 1 and interval_ms > 0:
                time.sleep(min(1.0, interval_ms / 1000.0))

    def _scene_base(self, step, context):
        name = str(step.get("name", "BREATHE"))
        color = step.get("color")
        self.client.set_interaction_base(name=name, color=color)

    def _scene_segment_fill(self, step, context):
        segment = str(step.get("segment", "")).strip()
        color = self._parse_color(step.get("color"))
        if segment and color:
            self.client.fill_neopixel_segment_color(segment, color[0], color[1], color[2])

    def _scene_segment_anim(self, step, context):
        segment = str(step.get("segment", "")).strip()
        name = str(step.get("name", "PULSE")).strip()
        color = self._parse_color(step.get("color"))
        emotions = step.get("emotions")
        if isinstance(emotions, str):
            emotions = [emotions]
        iterations = step.get("iterations")
        if segment and name:
            self.client.set_neopixel_segment_effect(
                segment=segment, effect=name, color=color,
                emotions=emotions if isinstance(emotions, list) else None,
                iterations=iterations,
            )

    def _scene_preset(self, step, context):
        preset_name = str(step.get("name", "")).strip()
        if preset_name:
            self.client.apply_neopixel_preset(preset_name)

    def _scene_anim(self, step, context):
        name = str(step.get("name", ""))
        if name:
            speed = float(step.get("speed", 1.0))
            loop = bool(step.get("loop", False))
            self._trigger_animation(name, speed=speed, loop=loop)

    def _scene_head(self, step, context):
        if step.get("unless_watching") and getattr(getattr(self, "gaze", None), "looking_at", ""):
            return
        pan, tilt = (
            self._render_scene_text(step[axis], context) if isinstance(step.get(axis), str) else step.get(axis)
            for axis in ("pan", "tilt")
        )
        if pan is None and tilt is None:
            return
        cur_pan, cur_tilt = head_pose(self)
        target_pan = max(0, min(180, int(float(pan)))) if pan is not None else cur_pan
        target_tilt = max(0, min(180, int(float(tilt)))) if tilt is not None else cur_tilt
        self.state["current_pan"] = target_pan
        self.state["current_tilt"] = target_tilt
        self.client.move_head(target_pan, target_tilt)

    def _scene_speak(self, step, context):
        from .vocal_prosody import resolve_autonomy_language

        lang = resolve_autonomy_language(self)
        localized_tmpl = step.get(f"text_{lang}") if lang else None
        text_tmpl = str(localized_tmpl or step.get("text", "")).strip()
        if not text_tmpl:
            return
        text = self._render_scene_text(text_tmpl, context)
        emotion = step.get("emotion")
        if emotion is None:
            self._speak_with_mood(text)
        else:
            self._speak_with_mood(text, emotion=str(emotion))

    def _scene_sleep(self, step, context):
        ms = int(step.get("duration_ms", 0))
        if ms > 0 and getattr(self, "running", True) is not False:
            time.sleep(min(3.0, ms / 1000.0))

    _SCENE_HANDLERS = {
        "event": "_scene_event",
        "effect": "_scene_effect",
        "effect_burst": "_scene_effect_burst",
        "base": "_scene_base",
        "segment_fill": "_scene_segment_fill",
        "segment_anim": "_scene_segment_anim",
        "preset": "_scene_preset",
        "anim": "_scene_anim",
        "head": "_scene_head",
        "speak": "_scene_speak",
        "sleep": "_scene_sleep",
    }

    def _run_scene_step(self, typ: str, step: Dict[str, Any], context: Dict[str, Any]) -> None:
        handler_name = self._SCENE_HANDLERS.get(typ)
        if handler_name:
            getattr(self, handler_name)(step, context)

    @staticmethod
    def _render_scene_text(template: str, context: Dict[str, Any]) -> str:
        text = template
        for key, value in context.items():
            text = text.replace("{" + str(key) + "}", str(value))
        return text

    @staticmethod
    def _parse_color(raw: Any) -> tuple[int, int, int] | None:
        from modules.common.color_utils import parse_color
        return parse_color(raw)
