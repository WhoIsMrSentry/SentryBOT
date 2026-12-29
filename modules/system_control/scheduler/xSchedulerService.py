from __future__ import annotations
from fastapi import FastAPI

from contextlib import asynccontextmanager

from .config_loader import load_config
from .api.router import get_router
from .services.reminders import attach
from .services.runner import Scheduler
from .services.watches import attach_watches


from typing import Any, Dict, Optional

def create_app(
    config_path: str | None = None,
    services: Optional[Dict[str, Any]] = None,
) -> FastAPI:
    cfg = load_config(config_path)
    sched = Scheduler(
        jobs=cfg.get("jobs", []),
        gateway_base_url=str(cfg.get("gateway_base_url", "http://127.0.0.1:8080")),
        services=services,
        persist_path=cfg.get("persistence_path"),
    )
    reminders = attach(sched, cfg, services or {})
    watches = attach_watches(reminders, cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        sched.start()
        try:
            yield
        finally:
            await sched.stop()

    app = FastAPI(title="Scheduler Service", lifespan=lifespan)
    app.include_router(get_router(cfg, sched, reminders, watches))
    return app


if __name__ == "__main__":
    import uvicorn
    cfg = load_config(None)
    uvicorn.run(create_app(), host=str(cfg["server"]["host"]), port=int(cfg["server"]["port"]))
