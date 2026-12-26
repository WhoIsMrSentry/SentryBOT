from __future__ import annotations
from fastapi import APIRouter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from modules.voice.wakeword.xWakewordService import WakewordService


def get_router(service: "WakewordService") -> APIRouter:
    router = APIRouter()

    @router.get("/wakeword/healthz")
    async def healthz():
        st = service.status()
        return {"ok": bool(st.get("ok", False)), **st}

    @router.get("/wakeword/status")
    async def status():
        return service.status()

    @router.post("/wakeword/start")
    async def start():
        service.start_background()
        return {"ok": True, "listening": service.listening}

    @router.post("/wakeword/stop")
    async def stop():
        service.stop()
        return {"ok": True, "listening": service.listening}

    @router.post("/wakeword/calibrate/reset")
    async def reset_calibration():
        if hasattr(service, "reset_calibration"):
            return service.reset_calibration()
        return {"ok": False, "reason": "calibration_unsupported"}

    return router
