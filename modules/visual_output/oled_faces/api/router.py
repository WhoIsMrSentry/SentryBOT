from __future__ import annotations

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator


class ManualRequest(BaseModel):
    mode: Literal["bitmap", "animation", "logo", "gesture", "vibe", "test"] = "bitmap"
    name: str = Field(default="normal", min_length=1, max_length=64)
    duration_s: Optional[float] = Field(default=None, gt=0.0, le=300.0)
    loop: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("name must not be empty")
        return s


class EventRequest(BaseModel):
    type: str = Field(..., min_length=1, max_length=128)
    data: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("type")
    @classmethod
    def _strip_type(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("type must not be empty")
        return s


class SttTextRequest(BaseModel):
    text: str = Field(default="", max_length=512)
    duration_s: float = Field(default=4.5, gt=0.0, le=60.0)


class OrderRequest(BaseModel):
    """What a person wants to see: a mood for each eye (left and right as seen on the display), a drawing, or the usual."""

    left: Optional[str] = Field(default=None, max_length=32)
    right: Optional[str] = Field(default=None, max_length=32)
    picture: str = Field(default="", max_length=1400, description="base64, packed like frame_b64 of /oled_faces/frame")
    as_usual: bool = False

    @model_validator(mode="after")
    def _one_wish(self) -> "OrderRequest":
        if (self.left is None) != (self.right is None):
            raise ValueError("left and right belong together")
        if sum((self.left is not None, bool(self.picture), self.as_usual)) != 1:
            raise ValueError("exactly one of left and right, picture, as_usual")
        return self


def get_router(service: Any) -> APIRouter:
    r = APIRouter(prefix="/oled_faces", tags=["oled_faces"])

    @r.get("/healthz")
    def healthz() -> Dict[str, Any]:
        st = service.status()
        return {**st, "ok": bool(st.get("has_display"))}

    @r.get("/status")
    def status() -> Dict[str, Any]:
        return service.status()

    @r.get("/frame")
    def frame(pixels: bool = True) -> Dict[str, Any]:
        if hasattr(service, "frame_snapshot"):
            return service.frame_snapshot(include_pixels=bool(pixels))
        return {"ok": False, "has_display": False, "width": 128, "height": 64, "frame_b64": ""}

    @r.get("/catalog")
    def catalog() -> Dict[str, Any]:
        from ..services.catalog_registry import (
            MOTOR_ACTIVITIES,
            MOTOR_GESTURES,
            MOTOR_MOODS,
            MOTOR_VIBES,
            build_motor_event_map,
        )
        events = build_motor_event_map()
        return {
            "moods": list(MOTOR_MOODS),
            "gestures": list(MOTOR_GESTURES),
            "activities": list(MOTOR_ACTIVITIES),
            "vibes": list(MOTOR_VIBES),
            "events": events,
            "trigger_examples": {
                "mood": "POST /oled_faces/event {\"type\": \"emotion:chill\"}",
                "gesture": "POST /oled_faces/event {\"type\": \"gesture:nod\"}",
                "activity": "POST /oled_faces/event {\"type\": \"activity:debugging\"}",
                "vibe": "POST /oled_faces/manual {\"mode\": \"vibe\", \"name\": \"cylon\"}",
                "manual": "POST /oled_faces/manual {\"mode\": \"animation\", \"name\": \"deploying\"}",
            },
        }

    @r.post("/manual")
    def manual(payload: ManualRequest) -> Dict[str, Any]:
        if payload.duration_s is None and payload.loop is None:
            return service.apply_manual(mode=payload.mode, name=payload.name)
        return service.apply_manual(
            mode=payload.mode,
            name=payload.name,
            duration_s=payload.duration_s,
            loop=payload.loop,
        )

    @r.post("/order")
    def order(payload: OrderRequest) -> Dict[str, Any]:
        eyes = (payload.left, payload.right) if payload.left is not None and payload.right is not None else None
        return service.order(eyes=eyes, picture=payload.picture)

    @r.post("/event")
    def push_event(payload: EventRequest) -> Dict[str, Any]:
        service.on_interaction_event(payload.type, payload.data)
        return {"ok": True}

    @r.post("/stt_text")
    def post_stt_text(payload: SttTextRequest) -> Any:
        text = payload.text.strip()
        eng = getattr(getattr(service, "display", None), "_engine", None)
        if eng is not None:
            eng.set_stt_text(text, duration_s=payload.duration_s)
            drv = getattr(getattr(service, "display", None), "_driver", None)
            if text and drv is not None and hasattr(drv, "notify_activity"):
                drv.notify_activity()
            return {"ok": True, "text": text, "cleared": not bool(text)}
        return JSONResponse(status_code=503, content={"ok": False, "error": "engine not started"})

    return r
