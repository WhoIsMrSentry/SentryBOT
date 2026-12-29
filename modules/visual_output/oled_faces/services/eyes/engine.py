"""EyeEngine -- threaded renderer wiring the three layers (mood / gesture / activity).

The moving layer holds ONE move at a time: a blink or a gesture. A commanded
gesture preempts it; the automatic blink and the mood-change mask-blink only fire
when it is free, so moves never overlap. A mood change that arrives while it is
busy waits in `_pending` and applies (masked) the moment it frees. A separate
eased pose (gaze + size) glides toward its target, so everything settles, never snaps.

While the robot speaks (`voice` gives a loudness) a mouth moves below the eyes and no
activity is shown: it has stopped thinking and it looks at the person.

A person can ask for a face (`ask_eyes`, each eye may have its own) or for a drawing
(`ask_picture`). It stays for a while over the moods; an activity covers it, and of a
drawing also the talking face, for as long as they last.
"""
from __future__ import annotations

import math
import random
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from PIL import Image, ImageDraw

from .activities import ACT_EXPIRY, ACT_MOOD, ACTIVITIES, OVERLAYS, pose
from .gestures import BLINKS, GESTURE_FACE, GESTURE_FX, GESTURES_FN
from .moods import MOODS
from .primitives import ease, rounded_rect
from .vibes import VIBES, VibeState, render_vibe

_TAU_GAZE, _TAU_SIZE = 0.09, 0.11            # gaze / eye-size settle time-constants
_TAU_MOUTH, _TAU_TALK = 0.035, 0.08          # the mouth follows words, the face makes room for it
_MOUTH_Y, _MOUTH_TOP = 55, 43                # centre of the mouth, first row that is not for the eyes
_AUTO = ({"left", "right"}, 0.20, 1, 0.5)    # spontaneous blink (eyes, dur, reps, anchor)
_MASK = ({"left", "right"}, 0.24, 1, 0.5)    # blink that hides a mood's lid swap
_TR_MAP = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")


@dataclass(frozen=True)
class Asked:
    """What a person wants to see: a mood for each eye, or a drawing."""

    until: float
    eyes: Optional[Tuple[str, str]] = None
    picture: Optional[Image.Image] = None


class EyeEngine:
    def __init__(self, show, *, width=128, height=64, fps=30,
                 eye_w=36, eye_h=36, radius=12, gap=10,
                 set_brightness=None, bright=None, initial_contrast=None,
                 widgets=True,
                 voice: Optional[Callable[[float], Optional[float]]] = None):  # bright = explicit cap; None preserves panel contrast
        self._show = show
        self._set_brightness, self._bright = set_brightness, bright
        self._base_contrast = initial_contrast
        self._widgets = bool(widgets)
        self._voice = voice                              # loudness 0..1 at a wall-clock time, None = silent
        self._mouth = self._talk = 0.0                   # how far it is open; how far the eyes made room
        self._talking = False
        self._cur_bright = initial_contrast if bright is None else None
        self.W, self.H, self.fps = width, height, max(5, fps)
        self.eye_w, self.eye_h, self.radius, self.gap = eye_w, eye_h, radius, gap
        self.base_lx = (width - (2 * eye_w + gap)) // 2
        self.base_ly = (height - eye_h) // 2
        self._img = Image.new("1", (width, height), 0)   # one reused frame buffer
        self._draw = ImageDraw.Draw(self._img)
        self._vibe_state = VibeState()

        self.gx = self.gy = 0.0                          # eased pose (thread-only)
        self.ew, self.eh = float(eye_w), float(eye_h)

        self._lock = threading.Lock()                    # guards the fields below
        self.mood = "neutral"
        self._pending = None                             # mood waiting for the layer to free
        self.look_x = self.look_y = 0.0                  # resting gaze target
        self._blink = self._gesture = self._activity = None
        self._activity_start = 0.0
        self._restore_mood = None                        # mood to return to after a face-swapping gesture
        self._mood_before = None                         # mood to return to after an activity with a face of its own
        self._next_blink = self._next_idle = 0.0
        self._asked: Optional[Asked] = None              # what a person wants to see instead of the mood
        self._vibe = None                                # retro full-screen loop (eyes hidden)
        self._widget_battery = ""                        # top-strip widget state
        self._widget_text = ""
        self._subtitle_text: Optional[str] = None
        self._subtitle_expiry: float = 0.0
        self._stop = threading.Event()
        self._thread = None

    # ------------------------------------------------------------------ API
    def set_stt_text(self, text: str, duration_s: float = 4.5) -> None:
        """Display or clear recognized STT speech text at the bottom of the OLED face."""
        clean = str(text or "").strip()
        with self._lock:
            if not clean:
                self._subtitle_text = None
                self._subtitle_expiry = 0.0
                return
            self._subtitle_text = clean
            self._subtitle_expiry = time.monotonic() + max(0.5, float(duration_s))

    def set_vibe(self, name: Optional[str]) -> None:
        """Play a retro full-screen vibe loop; 'idle'/None clears it (eyes return)."""
        n = (name or "idle").lower()
        with self._lock:
            self._vibe = n if n in VIBES and n != "idle" and self._wish(time.monotonic()) is None else None

    def set_widget(self, kind: str, value: str = "") -> None:
        """Feed the top status strip: kind 'battery' (e.g. '84%') or 'text'."""
        kind = (kind or "").lower()
        value = str(value or "")
        with self._lock:
            if kind == "battery":
                self._widget_battery = value
            elif kind == "text":
                self._widget_text = value

    def ask_eyes(self, left: str, right: str, stays_s: float) -> bool:
        """Show these moods, left and right as seen on the display. False: there is no such mood."""
        if left not in MOODS or right not in MOODS:
            return False
        with self._lock:
            self._begin_wish(Asked(until=time.monotonic() + stays_s, eyes=(left, right)))
            if not (self._blink or self._gesture):
                self._begin_blink(time.monotonic(), _MASK)
        return True

    def ask_picture(self, picture: Image.Image, stays_s: float) -> None:
        """Show this drawing, one bit for each dot, on the whole display."""
        with self._lock:
            self._begin_wish(Asked(until=time.monotonic() + stays_s, picture=picture))

    def as_usual(self) -> None:
        """The robot has its face back."""
        with self._lock:
            self._asked = None

    def asked(self) -> Optional[Asked]:
        with self._lock:
            return self._wish(time.monotonic())

    def set_gaze(self, x: float, y: float, hold_s: float = 3.0) -> None:
        """Direct eye pupils towards target coordinate (gaze/face tracking)."""
        with self._lock:
            self.look_x = max(-16.0, min(16.0, float(x)))
            self.look_y = max(-7.0, min(7.0, float(y)))
            self._next_idle = time.monotonic() + max(1.0, float(hold_s))

    def start(self):
        if not (self._thread and self._thread.is_alive()):
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="eye-engine", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.5)

    def set_mood(self, mood):
        m = mood.lower() if mood and mood.lower() in MOODS else "neutral"
        with self._lock:
            self._mood_before = None                     # a new mood outlives the activity
            self._wear(m)

    def play_gesture(self, name):
        """Play a commanded blink/gesture; it preempts whatever is on the moving
        layer, so a sent emote is never dropped or overwritten by a default."""
        name = (name or "none").lower()
        now = time.monotonic()
        with self._lock:
            if self._restore_mood is not None:           # a prior face-gesture is interrupted -> restore its mood first
                self.mood, self._restore_mood = self._restore_mood, None
            if name in BLINKS:
                self._begin_blink(now, BLINKS[name])
            elif name in GESTURES_FN:
                self._blink = None
                self._gesture = {"kind": name, "start": now, "dur": GESTURES_FN[name][0]}
                if name in GESTURE_FACE:                  # wear another mood for the gesture, restore it when done
                    self._restore_mood = self.mood
                    self.mood, self._pending = GESTURE_FACE[name], None

    def set_activity(self, name):
        """Loop a status animation (thinking/scanning/...); 'idle' stops it. Each busy
        activity also wears a fitting face (thinking -> focused, ...)."""
        name = (name or "idle").lower()
        act = name if name in ACTIVITIES and name != "idle" else None
        with self._lock:
            if self._vibe is not None or (act and self._talking):  # the screen or the face is taken
                return
            if act == "listening" and self._activity != act:
                self.look_x = self.look_y = 0.0          # looks at whoever speaks, not where it glanced last
            self._activity = act
            self._activity_start = time.monotonic()
            if act in ACT_MOOD:
                self._mood_before = self._mood_before or self._pending or self.mood
                self._wear(ACT_MOOD[act])
            else:
                self._take_off()

    # -------------------------------------------------------------- internals
    def _begin_wish(self, asked):
        """What is shown now makes room for it (caller holds the lock)."""
        self._asked, self._vibe = asked, None

    def _wish(self, now) -> Optional[Asked]:
        return self._asked if self._asked is not None and now < self._asked.until else None

    def _shown_moods(self, now):
        """The moods of the left and the right eye (caller holds the lock)."""
        asked = self._wish(now)
        return asked.eyes if asked is not None and asked.eyes and self._activity is None else (self.mood, self.mood)

    def _wear(self, mood):
        """Change the face, hidden by a blink (caller holds the lock)."""
        self._restore_mood = None                        # cancels a pending gesture-restore
        if mood == self.mood:
            self._pending = None
        elif self._blink or self._gesture:               # busy -> apply (masked) once free
            self._pending = mood
        else:
            self.mood = mood
            self._begin_blink(time.monotonic(), _MASK)

    def _take_off(self):
        """The activity is over: back to the mood from before it (caller holds the lock)."""
        before, self._mood_before = self._mood_before, None
        if before is not None:
            self._wear(before)

    def _listen_to_itself(self, dt):
        """Follow the loudness of its own voice; the first word ends whatever activity was shown."""
        level = self._voice(time.time()) if self._voice is not None else None
        with self._lock:
            starts, self._talking = level is not None and not self._talking, level is not None
            if starts and self._activity is not None:
                self._activity = None
                self._take_off()
        self._mouth = ease(self._mouth, level or 0.0, dt, _TAU_MOUTH)
        self._talk = ease(self._talk, 1.0 if self._talking else 0.0, dt, _TAU_TALK)

    def _draw_mouth(self, d):
        """Closed lips to an open mouth, in the strip below the eyes."""
        d.rectangle([0, _MOUTH_TOP, self.W - 1, self.H - 1], fill=0)
        w, h = (24 + 10 * self._mouth) * self._talk, 2 + 13 * self._mouth
        x, y = (self.W - w) / 2 + self.gx / 2, _MOUTH_Y - h / 2
        rounded_rect(d, x, y, w, h, h / 2, 1)
        if h > 7:
            rounded_rect(d, x + 3, y + 2, w - 6, h - 4, (h - 4) / 2, 0)

    def _begin_blink(self, now, spec):
        """Start a blink, clearing the moving layer (caller holds the lock)."""
        eyes, dur, reps, anchor = spec
        self._gesture = None
        self._blink = {"eyes": set(eyes), "start": now, "dur": dur, "reps": reps, "anchor": anchor}

    def _run(self):
        now = last = time.monotonic()
        self._next_blink = now + random.uniform(2, 6)
        self._next_idle = now + random.uniform(1.5, 5)
        frame = 1.0 / self.fps
        while not self._stop.is_set():
            now = time.monotonic()
            dt = min(0.1, now - last)                     # clamp so a stall can't teleport the eyes
            last = now
            self._step(now, dt)
            try:
                self._show(self._render(now))
            except Exception:
                pass                                     # transient BLE/I2C hiccup -- keep going
            time.sleep(max(0.0, frame - (time.monotonic() - now)))

    def _step(self, now, dt):
        """Retire finished moves, schedule automatic ones, ease the pose to target."""
        self._listen_to_itself(dt)
        with self._lock:
            if self._blink and now - self._blink["start"] > self._blink["dur"]:
                self._blink = None
            if self._gesture and now - self._gesture["start"] > self._gesture["dur"]:
                self._gesture = None
                if self._restore_mood is not None:        # face-swapping gesture finished -> restore the original mood
                    self.mood, self._restore_mood = self._restore_mood, None
            free = not (self._blink or self._gesture)
            if free and self._pending:                       # masked deferred mood swap
                self.mood, self._pending = self._pending, None
                self._begin_blink(now, _MASK)
            elif free and now >= self._next_blink:           # spontaneous blink
                self._begin_blink(now, _AUTO)
                if self.mood in {"excited", "scared", "curious", "focused"}:
                    gap = random.uniform(1.0, 2.5)  # Hızlı/uyanık kırpma
                elif self.mood in {"sleepy", "sad", "relaxed", "bored"}:
                    gap = random.uniform(4.5, 8.5)  # Yavaş/süzülen kırpma
                else:
                    gap = random.uniform(2.5, 5.5)  # Doğal aralık
                self._next_blink = now + gap
            elif free and self._activity is None and now >= self._next_idle:  # idle glance
                self.look_x, self.look_y = (0.0, 0.0) if random.random() < 0.3 else \
                    (random.uniform(-16, 16), random.uniform(-7, 7))
                self._next_idle = now + random.uniform(1.5, 5)
            if self._activity and self._activity in ACT_EXPIRY:
                if ACT_EXPIRY[self._activity](now, self._activity_start):
                    self._activity = None
                    self._take_off()
            mood, act, look = self._shown_moods(now)[0], self._activity, (self.look_x, self.look_y)

        spec = MOODS.get(mood, MOODS.get("neutral", {}))
        base = self._bright if self._bright is not None else (
            self._base_contrast if self._base_contrast is not None else 255
        )
        target = min(int(spec.get("bright", base)), int(base))  # emote may dim, capped at active panel level
        if self._set_brightness and target != self._cur_bright:
            try:
                self._set_brightness(target)
                self._cur_bright = target
            except Exception:
                pass                                      # BLE hiccup -- retry next frame

        bw = self.eye_w + spec.get("dw", 0)
        bh = self.eye_h + spec.get("dh", 0)
        bh *= 1.0 - 0.2 * self._talk
        if act:
            tx, ty, hmult = pose(act, now)
            bh *= hmult
            if act == "listening":
                tx, ty = tx + look[0], ty + look[1]       # sways a little around the person
        else:
            tx, ty = look
        self.gx = ease(self.gx, tx, dt, _TAU_GAZE)
        self.gy = ease(self.gy, ty, dt, _TAU_GAZE)
        self.ew = ease(self.ew, bw, dt, _TAU_SIZE)
        self.eh = ease(self.eh, bh, dt, _TAU_SIZE)

    def _render(self, now):
        with self._lock:                                 # snapshot; the dicts are never mutated in place
            act, b, g, vibe = self._activity, self._blink, self._gesture, self._vibe
            moods, asked = self._shown_moods(now), self._wish(now)
            widget_battery = self._widget_battery
            widget_text = self._widget_text
            subtitle_text = self._subtitle_text
            subtitle_expiry = self._subtitle_expiry

        # blink: per-eye openness 1 -> 0 -> 1 (reps times); anchor = where the lid shuts
        ol = or_ = 1.0
        anchor = 0.5
        if b:
            o = 1.0 - abs(math.sin(min(1.0, (now - b["start"]) / b["dur"]) * b["reps"] * math.pi))
            anchor = b["anchor"]
            ol = o if "left" in b["eyes"] else ol
            or_ = o if "right" in b["eyes"] else or_

        # gesture: one enveloped move (dx, dy, convergence, scale_w, scale_h[, size-bias])
        dx, dy, conv = 0.0, -5.0 * self._talk, 0.0
        msw = msh = 1.0
        gbias = 0.0
        gkind = gph = genv = None
        if g:
            ph = min(1.0, (now - g["start"]) / g["dur"])
            gkind, gph, genv = g["kind"], ph, math.sin(ph * math.pi)
            ret = GESTURES_FN[g["kind"]][1](ph, genv)
            dx, dy, conv, msw, msh = ret[0], ret[1] + dy, ret[2], ret[3], ret[4]
            gbias = ret[5] if len(ret) > 5 else 0.0

        specs = [MOODS[mood] for mood in moods]
        extras = specs[0] if moods[0] == moods[1] else {}  # a hat or a cloud belongs to a whole face

        d = self._draw
        d.rectangle([0, 0, self.W - 1, self.H - 1], fill=0)   # clear the reused buffer
        if vibe is not None:                             # a vibe owns the whole canvas
            try:
                render_vibe(vibe, d, self.W, self.H, now, state=self._vibe_state)
            except Exception:
                pass                                     # a broken vibe must not kill the face
            return self._img                             # no widgets/eyes while a vibe runs
        if asked is not None and asked.picture is not None and not act and self._talk < 0.15:
            self._img.paste(asked.picture)
            return self._img
        slot = self.base_lx + self.gx + dx                    # left eye's slot origin
        eyes = () if extras.get("bare") else \
            ((slot, ol, False), (slot + self.eye_w + self.gap, or_, True))  # 'bare' draws no eyes
        for sx, openness, right in eyes:
            spec = specs[right]
            paint, tilt = spec.get("paint"), spec.get("tilt", 0.0)
            bias = spec.get("bias", 0.0) + gbias              # + = right eye bigger, left smaller
            es = 1.0 + (bias if right else -bias)             # parallax: the near eye swells
            w = max(2.0, (self.ew + spec.get("dw", 0) - specs[0].get("dw", 0)) * msw * es)
            ho = max(2.0, (self.eh + spec.get("dh", 0) - specs[0].get("dh", 0)) * msh * es)  # open height (before the blink)
            h = max(2.0, ho * openness)
            ex = sx + (self.eye_w - w) / 2 + (-conv if right else conv)
            ey = self.base_ly + self.gy + dy + (tilt if right else -tilt) \
                + (self.eye_h - ho) / 2 + (ho - h) * anchor   # centre, then shut lid to anchor
            r = min(w, h) * self.radius / self.eye_w
            rounded_rect(d, ex, ey, w, h, r, 1)
            if openness > 0.6 and paint:                      # lids drop out while (half-)blinked
                paint(d, ex, ey, w, h, r, right)
        if extras.get("decor"):
            extras["decor"](d, self.W, self.H, now, self.gx, self.gy)
        if act in OVERLAYS:
            OVERLAYS[act](d, self.W, self.H, now)
        if gkind in GESTURE_FX:                           # gesture-time extras (e.g. a smoke cloud)
            GESTURE_FX[gkind](d, self.W, self.H, gph, genv)

        if self._talk > 0.15:
            self._draw_mouth(d)

        # Top status strip widgets: battery + custom text left, clock right
        if self._widgets:
            wtxt = " ".join(x for x in (widget_battery, widget_text) if x)
            clock = time.strftime("%H:%M")
            try:
                if wtxt:
                    d.text((2, 0), wtxt[:14], fill=1)
                d.text((self.W - d.textlength(clock) - 2, 0), clock, fill=1)
            except Exception:
                pass

        # STT recognized speech text banner overlay (128x64 bottom strip)
        if subtitle_text and now < subtitle_expiry and not self._talking:
            txt = subtitle_text.translate(_TR_MAP)
            d.rectangle([0, self.H - 14, self.W - 1, self.H - 1], fill=0)
            d.line([(0, self.H - 14), (self.W - 1, self.H - 14)], fill=1)
            display_txt = txt if len(txt) <= 21 else (txt[:19] + "..")
            d.text((2, self.H - 12), display_txt, fill=1)

        return self._img
