"""Two modules must not answer the same address: the later one is never asked and nobody notices.

``/status`` told about voice profiles instead of the gateway for months.
"""
from __future__ import annotations

from collections import defaultdict

from fastapi import FastAPI

from modules.gateway.api.router import get_router
from modules.gateway.config_loader import load_config
from modules.gateway.services.bootstrap import bootstrap


def _addresses(app):
    for route in app.routes:
        for one in route.effective_route_contexts() if hasattr(route, "effective_route_contexts") else (route,):
            for method in (getattr(one, "methods", None) or set()) - {"HEAD"}:
                yield (method, one.path), one.endpoint.__module__


def test_no_address_is_taken_twice(monkeypatch):
    monkeypatch.setenv("SENTRYBOT_DISABLE_AUTOSTART", "true")
    app, cfg = FastAPI(), load_config(None)
    app.include_router(get_router(cfg, bootstrap(app, cfg)))
    asked = defaultdict(list)
    for address, owner in _addresses(app):
        asked[address].append(owner)
    assert len(asked) > 200
    assert {address: owners for address, owners in asked.items() if len(owners) > 1} == {}
    assert asked["GET", "/status"] == ["modules.gateway.api.router"]
