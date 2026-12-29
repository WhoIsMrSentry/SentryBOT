"""Procedural Pip-style face renderer backed by Pi SSD1306 I2C."""
from __future__ import annotations
OLED_FACE_RENDERER_COMPATIBILITY_CONTRACT = True
OLED_FACE_RENDERER_ROLE = "pip_engine_compatibility_renderer"


from typing import Any, Dict, Optional, Tuple

from .eyes.engine import EyeEngine
from .legacy_map import FaceCommand, resolve_animation, resolve_bitmap, resolve_gesture, resolve_logo
from .pi_ssd1306_driver import PiSsd1306Driver


def _own_voice() -> Any:
    """Loudness of what the loudspeaker of this process plays; None where there is no voice module."""
    try:
        from modules.voice.played_sound import played_sound
    except Exception:
        return None
    return played_sound().loudness


class FaceRenderer:
    def __init__(self, cfg: Optional[Dict[str, Any]] = None):
        display_cfg = dict(cfg or {})
        self._fps = int(display_cfg.pop("fps", 24))
        raw_bright = display_cfg.pop("brightness", None)
        self._brightness: Optional[int] = int(raw_bright) if raw_bright is not None else None
        self._widgets = bool(display_cfg.get("widgets", True))
        self._driver = PiSsd1306Driver(display_cfg)
        self._engine: Optional[EyeEngine] = None
        self._pinned_activity: Optional[str] = None

    def begin(self) -> bool:
        ok = self._driver.begin()
        if not ok and not bool(getattr(self._driver, "enabled", True)):
            return False
        if self._engine is None:
            self._engine = EyeEngine(
                self._driver.show_pil_image,
                width=self._driver.width,
                height=self._driver.height,
                fps=self._fps,
                set_brightness=self._driver.set_brightness,
                bright=self._brightness,
                initial_contrast=self._driver.contrast,
                widgets=self._widgets,
                voice=_own_voice(),
            )
            self._engine.start()
        return bool(ok)

    def close(self) -> None:
        if self._engine is not None:
            self._engine.stop()
            self._engine = None
        self._driver.close()

    def status(self) -> Dict[str, Any]:
        st = dict(self._driver.status())
        st["renderer"] = "pip_eyes"
        st["fps"] = self._fps
        st["pinned_activity"] = self._pinned_activity
        st["engine_running"] = bool(self._engine and self._engine._thread and self._engine._thread.is_alive())
        return st

    def pin_activity(self, name: Optional[str]) -> None:
        self._pinned_activity = str(name).strip().lower() if name else None

    def look_at(self, x: float, y: float, hold_s: float) -> None:
        """Turn the eyes; x and y from -1 to 1, seen by whoever stands in front."""
        if self._engine is not None:
            self._engine.set_gaze(16.0 * x, 7.0 * y, hold_s)

    def show_order(self, *, eyes: Optional[Tuple[str, str]] = None, picture: Any = None, stays_s: float = 0.0) -> bool:
        """What a person wants to see over the moods of the robot; nothing gives the robot its face back."""
        if self._engine is None:
            return False
        self._driver.notify_activity()
        if eyes is not None:
            return self._engine.ask_eyes(*eyes, stays_s)
        if picture is not None:
            self._engine.ask_picture(picture, stays_s)
        else:
            self._engine.as_usual()
        return True

    def asked(self) -> Any:
        return None if self._engine is None else self._engine.asked()

    def play_gesture(self, name: str) -> None:
        """A blink or a nod on top of the present face."""
        cmd = resolve_gesture(name)
        if self._engine is not None and cmd.gesture:
            self._engine.play_gesture(cmd.gesture)

    def stop_loops(self) -> None:
        self._pinned_activity = None
        if self._engine is not None:
            self._engine.set_activity("idle")
            if hasattr(self._engine, "set_vibe"):
                self._engine.set_vibe("idle")

    def show_test_pattern(self) -> bool:
        self.stop_loops()
        return self._driver.show_test_pattern()

    def apply(self, mode: str, name: str) -> bool:
        if self._engine is None:
            return False
        self._driver.notify_activity()

        m = str(mode or "bitmap").strip().lower()
        n = str(name or "").strip().lower()
        if m == "test":
            return self.show_test_pattern()
        if m == "vibe":
            self._pinned_activity = None
            return self._run_vibe(n)
        if m == "logo":
            self._pinned_activity = None
            return self._run(resolve_logo())
        if m == "gesture":
            self._pinned_activity = None
            return self._run(resolve_gesture(n))
        if m == "animation":
            cmd = resolve_animation(n)
            if cmd.activity and cmd.activity != "idle":
                self._pinned_activity = cmd.activity
            else:
                self._pinned_activity = None
            return self._run(cmd)
        self._pinned_activity = None
        return self._run(resolve_bitmap(n))

    def _run_vibe(self, name: str) -> bool:
        eng = self._engine
        if eng is None:
            return False
        try:
            eng.set_vibe(name)                           # 'idle' clears a running vibe
            return True
        except Exception:
            return False

    def _run(self, cmd: FaceCommand) -> bool:
        eng = self._engine
        if eng is None:
            return False
        try:
            activity = self._pinned_activity or cmd.activity
            if activity:
                eng.set_activity(activity)
            else:
                eng.set_activity("idle")
            if cmd.mood is not None:
                eng.set_mood(cmd.mood)
            if cmd.gesture:
                eng.play_gesture(cmd.gesture)
            return True
        except Exception:
            return False
