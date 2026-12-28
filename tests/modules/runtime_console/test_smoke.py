from __future__ import annotations

from modules.runtime_console import publish_event


def test_smoke_event_bus():
    event = publish_event("VISION", "Camera ready", status="OK", duration_ms=12)
    assert (event.channel, event.message, event.status) == ("VISION", "Camera ready", "OK")


def test_http_router_healthz():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from modules.runtime_console.api.router import router

    app = FastAPI()
    app.include_router(router)
    resp = TestClient(app).get("/runtime_console/healthz")
    assert resp.status_code == 200
    assert resp.json().get("ok") is True
