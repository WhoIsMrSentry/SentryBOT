from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException


def get_things_router(processor: Any) -> APIRouter:
    r = APIRouter(prefix="/things", tags=["vlm-things"])

    def _finder() -> Any:
        finder = getattr(processor, "object_finder", None)
        if finder is None:
            raise HTTPException(status_code=503, detail="object finder not available")
        return finder

    @r.post("/find", summary="Look for a thing now; also tells where and when it was seen last")
    def find_thing(body: Dict[str, Any]) -> Dict[str, Any]:
        name = str(body.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="name required")
        return _finder().find(name)

    @r.post("/stop", summary="End a running search")
    async def stop_search() -> Dict[str, Any]:
        _finder().stop_search()
        return {"ok": True}

    return r
