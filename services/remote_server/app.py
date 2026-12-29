"""One program, one address, one key: brain, voice and pictures are parts of it that can be left out."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, Optional, Protocol

from fastapi import APIRouter, FastAPI
from fastapi.staticfiles import StaticFiles

from . import settings as server_settings
from .guard import Guard

STUDIO = Path(__file__).with_name("studio")


class Part(Protocol):
    router: APIRouter

    def health(self) -> Dict[str, Any]: ...

    async def close(self) -> None: ...


def _brain(settings: Dict[str, Any]) -> Part:
    from .brain import Brain

    return Brain(settings)


def _voice(settings: Dict[str, Any]) -> Part:
    from .voice import Voice

    return Voice(settings)


def _pictures(settings: Dict[str, Any]) -> Part:
    from .pictures.routes import Pictures

    return Pictures(settings)


PARTS: Dict[str, Callable[[Dict[str, Any]], Part]] = {"brain": _brain, "voice": _voice, "pictures": _pictures}


def create_app(settings: Optional[Dict[str, Any]] = None, *, parts: Optional[Dict[str, Part]] = None) -> FastAPI:
    settings = settings or server_settings.load()
    if parts is None:
        parts = {name: make(settings) for name, make in PARTS.items() if settings[name]["enabled"]}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        for part in parts.values():
            await part.close()

    app = FastAPI(title="SentryBOT remote server", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    for part in parts.values():
        app.include_router(part.router)

    @app.get("/healthz")
    def healthz() -> Dict[str, bool]:
        """Open to everybody, so it tells nothing else."""
        return {"ok": True}

    @app.get("/status")
    def status() -> Dict[str, Any]:
        found = {name: part.health() for name, part in parts.items()}
        return {"ok": all(one["ready"] for one in found.values()), "parts": found}

    if "voice" in parts:
        app.mount("/studio", StaticFiles(directory=STUDIO, html=True))
    app.add_middleware(Guard, token=settings["token"], per_minute=settings["requests_per_minute"],
                       max_body_mb=settings["max_body_mb"], open_paths=("/healthz", "/studio"))
    return app
