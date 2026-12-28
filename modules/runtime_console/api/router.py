from __future__ import annotations

import asyncio
import hmac
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from starlette.staticfiles import StaticFiles

from modules.gateway.readiness import until_the_end

from ..config_loader import load_config
from ..event_bus import get_event_bus
from ..services.moments import Moments
from ..services.pages import PAGES
from ..services.stage import Robot, StageFeed
from ..services.web_snapshot import build_console_snapshot, dispatch_hardware_action

_DEFAULT_WEB_DIR = Path(__file__).resolve().parent.parent / "web"
_SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "Connection": "keep-alive", "X-Accel-Buffering": "no"}
# Windows asks its registry for these and gets text/plain; a browser then refuses the script.
_MEDIA_TYPES = {
    ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".glb": "model/gltf-binary",
    ".woff2": "font/woff2",
}


def _configured_auth_token() -> str:
    return str(os.getenv("SENTRYBOT_RUNTIME_CONSOLE_TOKEN", "")).strip()


def _is_within_dir(target: Path, base_dir: Path) -> bool:
    try:
        target.resolve().relative_to(base_dir.resolve())
        return True
    except Exception:
        return False


def _authorize_console_request(request: Request) -> None:
    expected = _configured_auth_token()
    if not expected:
        return
    auth = str(request.headers.get("authorization") or "").strip()
    bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    header_tok = str(request.headers.get("x-auth-token") or "").strip()
    query_tok = str(request.query_params.get("token") or "").strip()
    candidate = header_tok or bearer or query_tok
    if not candidate or not hmac.compare_digest(candidate, expected):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized runtime_console request",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _resolve_started(request: Request, bound_started: Optional[Mapping[str, Any]]) -> Mapping[str, Any]:
    app_started = getattr(getattr(request, "app", None), "state", None)
    state_started = getattr(app_started, "started", None) if app_started is not None else None
    if isinstance(state_started, Mapping) and state_started:
        return state_started
    return bound_started if bound_started is not None else {}


def _page(web_dir: Path, name: str) -> HTMLResponse:
    page = web_dir / name
    if not page.exists():
        return HTMLResponse("<h1>SentryBOT Web Console UI not found</h1>", status_code=404)
    return HTMLResponse(re.sub(r'(href|src)="\./', r'\1="/console/static/', page.read_text(encoding="utf-8")))


def _add_pages(r: APIRouter, web_dir: Path) -> None:
    files = StaticFiles(directory=web_dir, check_dir=False)

    @r.get("/console", response_class=HTMLResponse)
    def console_ui() -> HTMLResponse:
        return _page(web_dir, "index.html")

    @r.get("/console/classic", response_class=HTMLResponse)
    def console_classic() -> HTMLResponse:
        return _page(web_dir, "classic.html")

    @r.get("/console/static/{file_path:path}")
    def console_static(request: Request, file_path: str) -> Response:
        target = (web_dir / file_path).resolve()
        if not _is_within_dir(target, web_dir):
            return Response(status_code=403, content="invalid path")
        if not target.is_file():
            return Response(status_code=404)
        # Answers 304 when the browser already has this version: the robot's model is over a megabyte.
        response = files.file_response(target, target.stat(), request.scope)
        response.headers["Cache-Control"] = "no-cache"
        if response.status_code == 200 and target.suffix in _MEDIA_TYPES:
            response.headers["Content-Type"] = _MEDIA_TYPES[target.suffix]
        return response


def _add_stage(r: APIRouter, started: Optional[Mapping[str, Any]], moments: Optional[Moments]) -> None:
    def feed(request: Request) -> StageFeed:
        _authorize_console_request(request)
        return StageFeed(_resolve_started(request, started), load_config()["stage"])

    @r.get("/runtime_console/stage")
    def stage(request: Request) -> Dict[str, Any]:
        """What the robot does at this moment, whole."""
        return feed(request).picture()

    @r.get("/runtime_console/stage/stream")
    async def stage_stream(
        request: Request, max_frames: Optional[int] = Query(default=None, ge=1, le=1000)
    ) -> StreamingResponse:
        """The same, live: first whole, then only what is different."""
        pictures, pause_s = feed(request), 1.0 / float(load_config()["stage"]["hz"])

        async def _pictures():
            sent = 0
            while max_frames is None or sent < max_frames:
                if await request.is_disconnected():
                    return
                picture = await asyncio.to_thread(pictures.picture)
                yield f"data: {json.dumps(picture, ensure_ascii=False, default=str)}\n\n"
                sent += 1
                await asyncio.sleep(pause_s)

        return StreamingResponse(until_the_end(_pictures()), media_type="text/event-stream", headers=_SSE_HEADERS)

    @r.get("/runtime_console/page/{name}")
    def page(request: Request, name: str) -> Dict[str, Any]:
        """What the page Kamera or Hafıza shows."""
        _authorize_console_request(request)
        if name not in PAGES:
            raise HTTPException(status_code=404, detail="unknown page")
        return PAGES[name](Robot(_resolve_started(request, started)))

    @r.get("/runtime_console/moment/{line}")
    def moment(request: Request, line: int) -> Dict[str, Any]:
        """How the robot stood when this line of the log was written; several pictures for a conversation."""
        _authorize_console_request(request)
        return {"ok": True, "pictures": moments.of(line) if moments is not None else []}


def _not_done(exc: Exception) -> Tuple[int, str]:
    """What a person reads when an order did not reach the board."""
    text = str(exc)
    if "arbiter" in text.lower():
        return 409, "Robot başını şu anda başka bir iş için tutuyor."  # 403 would make the consoles ask for a key
    if isinstance(exc, OSError) or "unreachable" in text:
        return 503, "Ana karta ulaşılamıyor."
    return 503, text


def get_router(
    started: Optional[Mapping[str, Any]] = None,
    *,
    static_dir: Optional[Path] = None,
    moments: Optional[Moments] = None,
) -> APIRouter:
    """Build the runtime_console HTTP/SSE/Web UI router."""
    web_dir = (static_dir or _DEFAULT_WEB_DIR).resolve()
    r = APIRouter(tags=["runtime_console"])

    @r.get("/runtime_console/healthz")
    def healthz() -> dict:
        return {"ok": True, "events": len(list(get_event_bus().iter()))}

    @r.get("/runtime_console/events")
    def events(request: Request, limit: int = Query(default=20, ge=1, le=200)) -> dict:
        _authorize_console_request(request)
        return {"ok": True, "events": [event.__dict__ for event in get_event_bus().tail(limit)]}

    @r.get("/runtime_console/esp/state")
    def esp_state(request: Request, timeout: Optional[float] = Query(default=None, ge=0.05, le=10.0)) -> Dict[str, Any]:
        _authorize_console_request(request)
        mods = _resolve_started(request, started)
        ardu = mods.get("arduino")
        if ardu is None:
            return {"ok": False, "error": "arduino service unavailable", "state": {}}
        try:
            if hasattr(ardu, "get_esp_state"):
                return ardu.get_esp_state(timeout=timeout)
            return {"ok": False, "error": "esp_state_unsupported", "state": {}}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "bridge": getattr(ardu, "esp_bridge_status", lambda: {})(), "state": {}}

    @r.get("/runtime_console/snapshot")
    def snapshot(
        request: Request,
        pixels: bool = Query(default=True),
        static: bool = Query(default=True),
    ) -> Dict[str, Any]:
        _authorize_console_request(request)
        mods = _resolve_started(request, started)
        return build_console_snapshot(mods, include_oled_pixels=pixels, include_static=static)

    @r.get("/runtime_console/stream")
    async def stream(
        request: Request,
        hz: float = Query(default=4.0, ge=0.5, le=12.0),
        pixels: bool = Query(default=True),
        max_frames: Optional[int] = Query(default=None, ge=1, le=1000),
    ) -> StreamingResponse:
        _authorize_console_request(request)
        mods = _resolve_started(request, started)
        interval_s = 1.0 / float(hz)

        async def _event_stream():
            sent = 0
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    snap = build_console_snapshot(
                        mods,
                        include_oled_pixels=pixels,
                        include_static=(sent == 0),
                    )
                    payload = json.dumps(snap, ensure_ascii=False, default=str)
                    yield f"event: snapshot\ndata: {payload}\n\n"
                    sent += 1
                    if max_frames is not None and sent >= max_frames:
                        break
                    await asyncio.sleep(interval_s)
            except asyncio.CancelledError:
                return

        return StreamingResponse(
            until_the_end(_event_stream()),
            media_type="text/event-stream",
            headers=_SSE_HEADERS,
        )

    @r.post("/runtime_console/hardware/action")
    def hardware_action(
        request: Request,
        body: Dict[str, Any] = Body(...),
    ) -> Dict[str, Any]:
        _authorize_console_request(request)
        mods = _resolve_started(request, started)
        try:
            return dispatch_hardware_action(mods, body)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (OSError, RuntimeError) as exc:
            code, detail = _not_done(exc)
            raise HTTPException(status_code=code, detail=detail) from exc

    _add_stage(r, started, moments)
    _add_pages(r, web_dir)
    return r


router = get_router()
