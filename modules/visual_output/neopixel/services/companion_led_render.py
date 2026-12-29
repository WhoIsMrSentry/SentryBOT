from __future__ import annotations

import logging
import math
import time
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional

from .companion_led_helpers import Color, _StickSegment, _parse_hex_color, _safe_float

logger = logging.getLogger("neopixel.companion_render")


class CompanionLedRenderMixin:
    """Frame renderers for jewel and stick brows."""

    _driver: Any
    _sticks: List[_StickSegment]
    _jewel_start: int
    _jewel_count: int
    _center_rel: int
    _stick_off: Color
    _lock: Any
    _think_phase: int
    _thinking_color: Color
    _eye_color: Color
    _eye_phase: float
    _tick_ms: float
    _eye_breathe_ms: float
    _think_step_ms: float
    _face_frame: Dict[str, Any]
    _face_frame_expires_at: float
    _face_profiles: Dict[str, Any]
    _mode: str
    _wake_spin_started: float
    _wake_spin_duration_ms: float
    _wake_spin_color: Color
    _wake_spin_position: int
    _wake_spin_wait_ms: float
    _wake_spin_frame_tick: int
    _wake_chase_pos: int
    _speaking_level: float = 0.0
    _last_rendered_frame: Optional[Dict[int, Color]]
    _paint: Mapping[int, Color] = {}  # lights with a colour of their own; they win over every picture

    if TYPE_CHECKING:
        @staticmethod
        def _bounded(value: Any, default: float) -> float: ...
        def _kept_light(self) -> Optional[Color]: ...

    def _companion_indices(self) -> range:
        end = self._jewel_start + self._jewel_count
        for stick in self._sticks:
            end = max(end, stick.start + stick.count)
        return range(self._jewel_start, min(end, self._driver.num_leds))

    def _commit_frame(self, pixels: Dict[int, Color]) -> None:
        pixels = {**pixels, **self._paint}
        if getattr(self, "_last_rendered_frame", None) == pixels:
            return
        for idx, color in pixels.items():
            self._driver.set(idx, *color)
        self._driver.show()
        self._last_rendered_frame = dict(pixels)

    def _clear_companion_range(self) -> None:
        self._last_rendered_frame = None
        for i in self._companion_indices():
            self._driver.set(i, 0, 0, 0)
        self._driver.show()

    def _clear_sticks(self) -> None:
        for stick in self._sticks:
            for i in range(stick.count):
                idx = stick.start + i
                if idx < self._driver.num_leds:
                    self._driver.set(idx, *self._stick_off)

    def _render_thinking_frame(self) -> None:
        with self._lock:
            now = time.monotonic()
            step_s = max(0.02, self._think_step_ms / 1000.0)
            if (now - self._think_last_advance) >= step_s:
                self._think_phase = (self._think_phase + 1) % max(1, self._jewel_count - 1)
                self._eye_phase += self._tick_ms / max(200.0, self._eye_breathe_ms)
                self._think_last_advance = now
            phase = self._think_phase
            tc = self._thinking_color
            eye = self._eye_color

        pixels: Dict[int, Color] = {}
        ring_indices = [i for i in range(self._jewel_count) if i != self._center_rel]
        for rel in range(self._jewel_count):
            idx = self._jewel_start + rel
            if idx >= self._driver.num_leds:
                continue
            if rel == self._center_rel:
                pulse = 0.5 + 0.5 * math.sin(self._eye_phase * 2 * math.pi)
                pixels[idx] = (int(eye[0] * pulse), int(eye[1] * pulse), int(eye[2] * pulse))
                continue
            ring_pos = ring_indices.index(rel) if rel in ring_indices else 0
            if (ring_pos + phase) % 2 == 0:
                pixels[idx] = tc
            else:
                pixels[idx] = (int(tc[0] * 0.08), int(tc[1] * 0.08), int(tc[2] * 0.12))

        for stick in self._sticks:
            for i in range(stick.count):
                idx = stick.start + i
                if idx >= self._driver.num_leds:
                    break
                fade = 0.12 + 0.08 * math.sin((self._eye_phase + i * 0.2) * math.pi)
                pixels[idx] = (int(tc[0] * fade), int(tc[1] * fade), int(tc[2] * fade))
        self._commit_frame(pixels)

    def _render_eye_frame(self) -> None:
        kept = self._kept_light()
        with self._lock:
            eye = kept if kept is not None else self._eye_color

        self._eye_phase += self._tick_ms / max(200.0, self._eye_breathe_ms)
        pulse = 0.45 + 0.55 * (0.5 + 0.5 * math.sin(self._eye_phase * 2 * math.pi))
        opp = (255 - eye[0], 255 - eye[1], 255 - eye[2])
        pixels: Dict[int, Color] = {}

        for rel in range(self._jewel_count):
            idx = self._jewel_start + rel
            if idx >= self._driver.num_leds:
                break
            if rel == self._center_rel:
                pixels[idx] = (int(opp[0] * pulse), int(opp[1] * pulse), int(opp[2] * pulse))
            else:
                pixels[idx] = (int(eye[0] * 0.15), int(eye[1] * 0.15), int(eye[2] * 0.15))

        eyebrow_pulse = 0.2 + 0.5 * (0.5 + 0.5 * math.cos(self._eye_phase * math.pi))
        for stick in self._sticks:
            for i in range(stick.count):
                idx = stick.start + i
                if idx >= self._driver.num_leds:
                    break
                arch_factor = math.sin((i / max(1, stick.count - 1)) * math.pi)
                intensity = eyebrow_pulse * (0.4 + 0.6 * arch_factor)
                pixels[idx] = (int(eye[0] * intensity), int(eye[1] * intensity), int(eye[2] * intensity))

        self._commit_frame(pixels)

    def _render_listen_frame(self) -> None:
        """Distinct active listening visualization (pulsing aqua ring + brow wave)."""
        with self._lock:
            eye = self._eye_color

        self._eye_phase += (self._tick_ms * 1.6) / max(200.0, self._eye_breathe_ms)
        ring_pulse = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(self._eye_phase * 2.0 * math.pi))
        pixels: Dict[int, Color] = {}
        for rel in range(self._jewel_count):
            idx = self._jewel_start + rel
            if idx >= self._driver.num_leds:
                break
            if rel == self._center_rel:
                pixels[idx] = eye
            else:
                pixels[idx] = (
                    int(eye[0] * ring_pulse * 0.6),
                    int(eye[1] * ring_pulse * 0.6),
                    int(eye[2] * ring_pulse * 0.8),
                )
        for stick in self._sticks:
            for i in range(stick.count):
                idx = stick.start + i
                if idx >= self._driver.num_leds:
                    break
                ripple = 0.35 + 0.55 * (0.5 + 0.5 * math.sin((self._eye_phase * 2.0 + i * 0.35) * math.pi))
                pixels[idx] = (int(eye[0] * ripple), int(eye[1] * ripple), int(eye[2] * ripple))
        self._commit_frame(pixels)

    def _render_speaking_frame(self, level: float) -> None:
        """Brighter with every word: the brows fill from the middle, the jewel glows."""
        with self._lock:
            eye = self._eye_color
        self._speaking_level += (level - self._speaking_level) * (0.6 if level > self._speaking_level else 0.3)
        glow = 0.12 + 0.88 * self._speaking_level
        pixels: Dict[int, Color] = {}
        for rel in range(self._jewel_count):
            idx = self._jewel_start + rel
            if idx < self._driver.num_leds:
                pixels[idx] = self._dim(eye, glow if rel == self._center_rel else 0.7 * glow)
        for stick in self._sticks:
            middle = (stick.count - 1) / 2
            for i in range(stick.count):
                idx = stick.start + i
                if idx < self._driver.num_leds:
                    reach = (glow * (middle + 1) - abs(i - middle)) / max(1.0, middle)
                    pixels[idx] = self._dim(eye, glow * max(0.05, min(1.0, reach)))
        self._commit_frame(pixels)

    @staticmethod
    def _dim(color: Color, share: float) -> Color:
        return int(color[0] * share), int(color[1] * share), int(color[2] * share)

    def _render_face_frame(self) -> None:
        now = time.monotonic()
        with self._lock:
            frame = dict(self._face_frame)
            expired = bool(frame) and now >= self._face_frame_expires_at
            if expired:
                self._face_frame = {}
                self._mode = "eye"
                self._last_rendered_frame = None
        if not frame or expired:
            self._render_eye_frame()
            return
        eye = frame.get("eye", {})
        raw_eye_col = eye.get("color")
        eye_color = (
            raw_eye_col
            if isinstance(raw_eye_col, tuple)
            else _parse_hex_color(raw_eye_col, self._eye_color)
        )
        eye_brightness = _safe_float(eye.get("brightness", 0.75), 0.75, minimum=0.0, maximum=1.0)
        pulse_hz = _safe_float(eye.get("pulse_hz", 0.0), 0.0, minimum=0.0, maximum=20.0)
        pulse = 1.0 if pulse_hz <= 0.0 else 0.70 + 0.30 * (0.5 + 0.5 * math.sin(now * pulse_hz * 2.0 * math.pi))
        animation = str(frame.get("animation") or "").strip().upper()
        pixels: Dict[int, Color] = {}
        for rel in range(self._jewel_count):
            idx = self._jewel_start + rel
            if idx >= self._driver.num_leds:
                break
            level = eye_brightness * pulse
            pixels[idx] = (int(eye_color[0] * level), int(eye_color[1] * level), int(eye_color[2] * level))

        brows = frame.get("brows", {})
        for stick in self._sticks:
            spec = brows.get(stick.name, {}) if isinstance(brows, Mapping) else {}
            pose = str(spec.get("pose") or "neutral")
            profile = self._face_profiles.get(pose, self._face_profiles.get("neutral", {}))
            if not isinstance(profile, Mapping):
                profile = {}
            raw_brow_col = spec.get("color")
            color = (
                raw_brow_col
                if isinstance(raw_brow_col, tuple)
                else _parse_hex_color(raw_brow_col, eye_color)
            )
            intensity = _safe_float(
                spec.get("intensity", profile.get("intensity", 0.65)), 0.65, minimum=0.0, maximum=1.0
            )
            slope = _safe_float(profile.get("slope", 0.0), 0.0, minimum=-2.0, maximum=2.0)
            arch = _safe_float(profile.get("arch", 0.0), 0.0, minimum=0.0, maximum=1.0)
            phase = _safe_float(spec.get("phase", profile.get("phase", 0.0)), 0.0, minimum=0.0, maximum=1.0)
            # Only animate brows dynamically when eye pulses or a wave/dynamic semantic animation is selected
            wave_mod = (
                (0.82 + 0.18 * math.sin((now + phase) * 2.0 * math.pi))
                if (pulse_hz > 0.0 or animation in {"WAVE", "PULSE", "BREATHE", "SNOW", "STACK"})
                else 1.0
            )
            for physical_rel in range(stick.count):
                idx = stick.start + physical_rel
                if idx >= self._driver.num_leds:
                    break
                logical_rel = (stick.count - 1 - physical_rel) if stick.reverse else physical_rel
                progress = logical_rel / max(1, stick.count - 1)
                arch_factor = 1.0 - arch + arch * math.sin(progress * math.pi)
                level = self._bounded(intensity + slope * (progress - 0.5), intensity) * arch_factor * wave_mod
                pixels[idx] = (int(color[0] * level), int(color[1] * level), int(color[2] * level))
        self._commit_frame(pixels)

    def _render_wake_spin_frame(self) -> bool:
        with self._lock:
            started = self._wake_spin_started
            duration_s = self._wake_spin_duration_ms / 1000.0
            color = self._wake_spin_color
            position = self._wake_spin_position

        if (time.monotonic() - started) >= duration_s:
            self._clear_sticks()
            self._driver.show()
            return True

        pixels: Dict[int, Color] = {}
        for stick in self._sticks:
            for i in range(stick.count):
                idx = stick.start + i
                if idx < self._driver.num_leds:
                    pixels[idx] = self._stick_off
        r, g, b = color
        n = self._jewel_count
        steps_per_advance = max(1, int(self._wake_spin_wait_ms / max(1.0, self._tick_ms)))
        with self._lock:
            self._wake_spin_frame_tick += 1
            if self._wake_spin_frame_tick >= steps_per_advance:
                self._wake_spin_frame_tick = 0
                position += 1
                self._wake_spin_position = position
            else:
                position = self._wake_spin_position
        for rel in range(n):
            idx = self._jewel_start + rel
            if idx >= self._driver.num_leds:
                continue
            sin_val = math.sin((rel + position) * 1.0) * 127 + 128
            ratio = sin_val / 255.0
            pixels[idx] = (int(r * ratio), int(g * ratio), int(b * ratio))
        self._commit_frame(pixels)
        return False

    def _render_wake_chase_frame(self) -> None:
        """Render an animated rotating chase around the jewel ring with bright center focus."""
        with self._lock:
            eye = self._eye_color
            ring_rels = [r for r in range(self._jewel_count) if r != self._center_rel]
            pos = self._wake_chase_pos
            if ring_rels:
                self._wake_chase_pos = (self._wake_chase_pos + 1) % len(ring_rels)

        pixels: Dict[int, Color] = {}
        for stick in self._sticks:
            for i in range(stick.count):
                idx = stick.start + i
                if idx < self._driver.num_leds:
                    pixels[idx] = self._stick_off

        center_idx = self._jewel_start + self._center_rel
        if center_idx < self._driver.num_leds:
            pixels[center_idx] = eye

        if ring_rels:
            head_rel = ring_rels[pos % len(ring_rels)]
            tail_rel = ring_rels[(pos - 1) % len(ring_rels)]
            for rel in ring_rels:
                idx = self._jewel_start + rel
                if idx >= self._driver.num_leds:
                    continue
                if rel == head_rel:
                    pixels[idx] = eye
                elif rel == tail_rel:
                    pixels[idx] = (int(eye[0] * 0.45), int(eye[1] * 0.45), int(eye[2] * 0.45))
                else:
                    pixels[idx] = (int(eye[0] * 0.12), int(eye[1] * 0.12), int(eye[2] * 0.12))
        self._commit_frame(pixels)
