from __future__ import annotations

import time
from typing import Dict, List, Optional

from fastapi import APIRouter, Body, Query
from pydantic import BaseModel, Field

from modules.common.color_utils import clamp_rgb, normalize_color

try:
    from ..emotions.loader import get_shared_store
    from ..services.runner import NeoRunner
except Exception:
    from modules.visual_output.neopixel.emotions.loader import get_shared_store  # type: ignore
    from modules.visual_output.neopixel.services.runner import NeoRunner  # type: ignore




def _refusal(runner: NeoRunner) -> str:
    asked = getattr(runner, "companion_status", dict)().get("asked_for")
    return "somebody asked for this light" if asked else "the robot is listening or talking"

# Pydantic models and helpers at module scope to avoid OpenAPI forward-ref issues
class AnimationInfo(BaseModel):
    name: str = Field(..., description="Internal animation key (use this when calling /animate)")
    title: str = Field(..., description="Human-friendly title shown in UI")


class AnimationsResponse(BaseModel):
    ok: bool
    animations: List[AnimationInfo]


class AnimateRequest(BaseModel):
    name: str = Field(
        ...,
        description="Animation key. Use /neopixel/animations to pick one",
        json_schema_extra={"example": "WAVE"},
    )
    color: Optional[str] = Field(None, description='Color as "R,G,B" or "#RRGGBB" (optional)')
    r: Optional[int] = Field(None, ge=0, le=255, description="Red channel (0-255)")
    g: Optional[int] = Field(None, ge=0, le=255, description="Green channel (0-255)")
    b: Optional[int] = Field(None, ge=0, le=255, description="Blue channel (0-255)")
    emotions: Optional[List[str]] = Field(None, description="Optional list of emotion names to pick colors from")
    iterations: Optional[int] = Field(None, description="How many iterations/repeats")
    segment: Optional[str] = Field(None, description="Optional segment name (e.g. jewel, stick)")
    force: bool = Field(False, description="Deactivate companion mode before applying manual animation")
    order: bool = Field(False, description="A person asked for it: waits for the end of the conversation and stays")


class PaintRequest(BaseModel):
    pixels: Dict[int, Optional[str]] = Field(
        ...,
        min_length=1,
        description='Light number to "#RRGGBB"; null gives the light back to the robot',
        json_schema_extra={"example": {"7": "#FF2D55", "3": None}},
    )


class PromptRequest(BaseModel):
    prompt: str = Field(..., description="Natural language prompt")
    context: Optional[dict] = Field(None, description="Conversation context")



class PresetUpsertRequest(BaseModel):
    name: str = Field(..., description="Preset name")
    spec: dict = Field(..., description="Preset segment mapping")


class EmotionsResponse(BaseModel):
    ok: bool
    emotions: List[str]


class CompanionModeRequest(BaseModel):
    mode: str = Field(..., description="off | listen | thinking | eye | wake_spin | wake_chase")
    eye_color: Optional[str] = Field(None, description='Optional "#RRGGBB" for center eye')


def _pretty(name: str) -> str:
    s = name.replace('_', ' ').title()
    s = s.replace('M Grad', 'Multi Grad').replace('M Wave', 'Multi Wave')
    s = s.replace('Alt', 'Alternating').replace('Wipe', 'Color Wipe')
    return s


def _recommended_list(all_names: List[str]) -> List[AnimationInfo]:
    preferred = [
        "RAINBOW", "RAINBOW_CYCLE", "BREATHE", "METEOR", "FIRE", "COMET", "WAVE", "PULSE",
        "TWINKLE", "WIPE", "CHASE", "SNOW", "ALT", "GRADIENT", "M_GRAD", "M_WAVE",
        "BOUNCE", "RUN", "STACK", "EYE_EYEBROW", "EMOTIONAL_PULSE", "BLINK",
    ]
    out: List[AnimationInfo] = []
    added = set()
    for n in preferred:
        if n in all_names:
            out.append(AnimationInfo(name=n, title=_pretty(n)))
            added.add(n)
    for n in all_names:
        if n in added:
            continue
        if len(out) >= 30:
            break
        out.append(AnimationInfo(name=n, title=_pretty(n)))
    return out


def _maybe_clear_companion(runner: NeoRunner, force: bool) -> None:
    if force and hasattr(runner, "companion_is_active") and runner.companion_is_active():
        runner.companion_set_mode("off")


def _parse_color_fields(req: AnimateRequest):
    if req.r is not None and req.g is not None and req.b is not None:
        return clamp_rgb(req.r, req.g, req.b)
    if req.color:
        return normalize_color(req.color)
    return None


class CompanionSemanticRequest(BaseModel):
    semantic: str = Field(..., min_length=1, description="Human-readable pet expression semantic")
    revision: str = Field("", max_length=128)
    duration_ms: Optional[int] = Field(None, ge=100, le=15000)


def get_router(runner: NeoRunner) -> APIRouter:
    r = APIRouter(prefix="/neopixel")
    # Expose available animation names for UI/Swagger (friendly view)
    @r.get("/animations", response_model=AnimationsResponse)
    def list_animations(show_all: bool = Query(False, description="Set true to return full animation list")):
        try:
            from ..services import ANIMATIONS  # type: ignore
        except Exception:
            from ..services import ANIMATIONS  # type: ignore
        names = sorted(list(ANIMATIONS.keys()))
        if show_all:
            payload = [AnimationInfo(name=n, title=_pretty(n)) for n in names]
        else:
            payload = _recommended_list(names)
        return {"ok": True, "animations": payload}

    @r.get("/emotions", response_model=EmotionsResponse)
    def list_emotions():
        store = get_shared_store()
        palette = store.load()
        names = sorted(list(palette.entries_by_emotion.keys()))
        return {"ok": True, "emotions": names}

    @r.get("/healthz")
    def healthz():
        payload = {"ok": True, "num_leds": runner.driver.num_leds}
        if hasattr(runner.driver, "power_status"):
            payload["power"] = runner.driver.power_status()
            payload["simulated"] = bool(payload["power"].get("simulated"))
        return payload

    @r.get("/frame")
    def frame():
        return {"ok": True, **runner.frame_snapshot()}

    @r.get("/segments")
    def segments():
        return {"ok": True, "segments": runner.list_segments()}

    @r.get("/presets")
    def presets():
        return {"ok": True, "presets": runner.list_presets(), "version": runner.preset_version()}

    @r.post("/preset/apply")
    def apply_preset(name: str = Query(..., description="preset name"), force: bool = False):
        if runner.get_preset(name) is None:
            return {"ok": False, "error": "unknown preset", "name": name}
        _maybe_clear_companion(runner, force)
        ok = runner.apply_preset(name)
        if not ok:
            return {"ok": False, "error": _refusal(runner), "name": name}
        return {"ok": True, "name": name}

    @r.get("/preset/get")
    def get_preset(name: str = Query(..., description="preset name")):
        data = runner.get_preset(name)
        if data is None:
            return {"ok": False, "error": "unknown preset", "name": name}
        return {"ok": True, "name": name, "spec": data, "version": runner.preset_version()}

    @r.post("/preset/set")
    def set_preset(
        body: PresetUpsertRequest = Body(...),
        persist: bool = Query(True, description="Persist to config file"),
    ):
        ok = runner.set_preset(body.name, body.spec, persist=persist)
        if not ok:
            return {"ok": False, "error": "invalid preset payload"}
        return {"ok": True, "name": body.name, "persisted": bool(persist), "version": runner.preset_version()}

    @r.delete("/preset/delete")
    def delete_preset(
        name: str = Query(..., description="preset name"),
        persist: bool = Query(True, description="Persist to config file"),
    ):
        ok = runner.delete_preset(name, persist=persist)
        if not ok:
            return {"ok": False, "error": "unknown preset", "name": name}
        return {"ok": True, "name": name, "persisted": bool(persist), "version": runner.preset_version()}

    @r.post("/clear")
    def clear(force: bool = False, order: bool = False):
        _maybe_clear_companion(runner, force)
        ok = runner.animate("OFF", order=True) if order and runner.companion_is_active() else runner.clear()
        return {"ok": ok, "error": None if ok else _refusal(runner)}

    @r.post("/fill")
    def fill(r_: int = 0, g: int = 0, b: int = 0, segment: Optional[str] = None, force: bool = False,
             order: bool = False):
        _maybe_clear_companion(runner, force)
        if order and not segment and runner.companion_is_active():
            return {"ok": runner.animate("SOLID", color=(r_, g, b), order=True)}
        if segment:
            ok = runner.fill_segment(segment, r_, g, b)
            if not ok:
                exists = bool(
                    runner._segment_ranges(segment)
                    if hasattr(runner, "_segment_ranges")
                    else any(seg["name"] == segment.strip().lower() for seg in runner.list_segments())
                )
                error = _refusal(runner) if exists else "unknown segment"
                return {"ok": False, "error": error, "segment": segment}
        else:
            ok = runner.fill(r_, g, b)
            if not ok:
                return {"ok": False, "error": _refusal(runner)}
        return {"ok": True}

    @r.post("/segment/clear")
    def clear_segment(name: str = Query(..., description="segment name")):
        ok = runner.clear_segment(name)
        if not ok:
            exists = bool(
                runner._segment_ranges(name)
                if hasattr(runner, "_segment_ranges")
                else any(seg["name"] == name.strip().lower() for seg in runner.list_segments())
            )
            error = _refusal(runner) if exists else "unknown segment"
            return {"ok": False, "error": error, "segment": name}
        return {"ok": True}

    @r.post("/rainbow")
    def rainbow(wait: float = 0.02, cycles: int = 3):
        ok = runner.rainbow(wait=wait, cycles=cycles)
        return {"ok": ok, "error": None if ok else _refusal(runner)}

    @r.post("/theater_chase")
    def theater_chase(r_: int = 255, g: int = 0, b: int = 0, wait: float = 0.05, cycles: int = 10):
        ok = runner.theater_chase(r_, g, b, wait=wait, cycles=cycles)
        return {"ok": ok, "error": None if ok else _refusal(runner)}

    @r.post("/effect")
    def run_effect(name: str = Query(..., description="effect name: rainbow|theater_chase|fill|clear")):
        name = name.lower()
        if name == "clear":
            ok = runner.clear()
        elif name == "fill":
            ok = runner.fill(255, 255, 255)
        elif name == "rainbow":
            ok = runner.rainbow()
        elif name == "theater_chase":
            ok = runner.theater_chase()
        else:
            return {"ok": False, "error": "unknown effect"}
        return {"ok": ok, "error": None if ok else _refusal(runner)}

    # Emote: parse text or list of emotions and show colors
    @r.post("/emote")
    def emote(
        text: Optional[str] = None,
        emotions: Optional[List[str]] = Query(None, description="Explicit emotions list"),
        emotion: Optional[str] = Query(None, description="Single emotion name (convenience)",),
        duration: float = 0.25,
    ):
        seq: List[str]
        # Priority: single `emotion` param, then list `emotions`, then text parsing
        if emotion:
            seq = [emotion.lower()]
        elif emotions:
            seq = [e.lower() for e in emotions]
        elif text:
            # naive extraction: check known keywords from a canonical list
            keywords = [
                'admiration','neutral','surprise','sadness','remorse','relief','realization','pride','optimism',
                'nervousness','love','joy','grief','gratitude','fear','excitement','embarrassment','disgust',
                'disapproval','disappointment','desire','curiosity','confusion','caring','approval','annoyance',
                'anger','amusement'
            ]
            low = text.lower()
            seq = [k for k in keywords if k in low]
            if not seq:
                seq = ["neutral"]
        else:
            seq = ["neutral"]
        store = get_shared_store()
        chosen = []
        applied = True
        hold_s = max(0.0, float(duration))
        for idx, emo in enumerate(seq):
            entry = store.random_entry(emo)
            chosen.append({"emotion": emo, "name": entry.name, "rgb": entry.color})
            ok_step = runner.show_color(*entry.color, duration=hold_s, clear_after=False)
            applied = bool(ok_step) and applied
            if len(seq) > 1 and idx < len(seq) - 1 and hold_s > 0.0 and ok_step:
                time.sleep(min(hold_s, 2.0))
        return {
            "ok": applied,
            "error": None if applied else _refusal(runner),
            "emotions": seq,
            "chosen": chosen,
        }

    @r.post("/emote_named")
    def emote_named(emotion: str, name: str, duration: float = 0.25):
        store = get_shared_store()
        entry = store.get_by_name(emotion, name)
        if not entry:
            return {"ok": False, "error": "not found"}
        ok = runner.show_color(*entry.color, duration=duration, clear_after=False)
        return {
            "ok": ok,
            "error": None if ok else _refusal(runner),
            "emotion": emotion,
            "name": entry.name,
            "rgb": entry.color,
        }

    @r.post("/animate")
    def animate(body: AnimateRequest = Body(...)):
        _maybe_clear_companion(runner, bool(body.force))
        color = _parse_color_fields(body)
        if body.name.strip().upper() in {"M_GRAD", "MULTI_GRADIENT", "M_WAVE", "MULTI_WAVE"}:
            if not body.emotions and color is None:
                return {
                    "ok": False,
                    "error": "emotions or color is required for multi-color animation",
                    "name": body.name,
                }
        ok = runner.animate(
            body.name,
            emotions=body.emotions,
            iterations=body.iterations,
            color=color,
            segment=body.segment,
            **({"order": True} if body.order else {}),
        )
        return {
            "ok": ok,
            "error": None if ok else _refusal(runner),
            "name": body.name,
            "emotions": body.emotions,
            "color": color,
            "iterations": body.iterations,
            "segment": body.segment,
        }

    @r.post("/paint")
    def paint(body: PaintRequest = Body(...)):
        """Single lights in a colour of their own. They stay for a long while and show whenever the robot is at rest."""
        colors = {index: normalize_color(text) for index, text in body.pixels.items()}
        if any(text is not None and colors[index] is None for index, text in body.pixels.items()):
            return {"ok": False, "error": "unknown colour"}
        ok = runner.paint(colors)
        return {"ok": ok, "error": None if ok else "unknown light"}

    @r.get("/companion/semantics")
    def companion_semantics():
        return {"ok": True, "semantics": runner.companion_semantic_catalog()}

    @r.post("/companion/semantic")
    def companion_semantic(body: CompanionSemanticRequest = Body(...)):
        ok = runner.companion_apply_semantic(
            body.semantic,
            revision=body.revision,
            duration_ms=body.duration_ms,
        )
        return {
            "ok": ok,
            "semantic": body.semantic,
            "revision": body.revision,
            "status": runner.companion_status(),
        }


    @r.get("/companion/status")
    def companion_status():
        return {"ok": True, **runner.companion_status()}

    @r.post("/companion/mode")
    def companion_mode(body: CompanionModeRequest = Body(...)):
        if body.eye_color:
            parsed = _parse_color_fields(
                AnimateRequest(name="X", color=body.eye_color, r=None, g=None, b=None)
            )
            if parsed:
                runner.companion_set_eye_color(*parsed)
        ok = runner.companion_set_mode(body.mode)
        return {"ok": ok, "mode": body.mode}

    @r.post("/prompt")
    def handle_prompt(body: PromptRequest = Body(...)):
        """Basic text-to-action parser for TriLayerRouter to prevent 404s."""
        prompt = body.prompt.lower()
        if "eye" in prompt or "göz" in prompt or "bak" in prompt:
            runner.companion_set_mode("eye")
            return {"ok": True, "message": "Set companion mode to eye."}
        if "think" in prompt or "düşün" in prompt:
            runner.companion_set_mode("thinking")
            return {"ok": True, "message": "Set companion mode to thinking."}
        if "off" in prompt or "kapat" in prompt:
            runner.companion_set_mode("off")
            return {"ok": True, "message": "Turned off companion LEDs."}
        
        # Fallback to emote extraction
        keywords = ['joy','sadness','anger','fear','surprise','disgust','neutral']
        emotions = [k for k in keywords if k in prompt]
        if emotions:
            store = get_shared_store()
            for idx, emo in enumerate(emotions):
                entry = store.random_entry(emo)
                runner.show_color(*entry.color, duration=0.25, clear_after=False)
                if len(emotions) > 1 and idx < len(emotions) - 1:
                    time.sleep(0.25)
            return {"ok": True, "message": f"Showed emotions: {emotions}"}
        
        return {"ok": True, "message": "No specific action taken."}

    return r
