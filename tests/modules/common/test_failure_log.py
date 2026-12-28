from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.common.failure_log import failure_counts, note_failure
from modules.gateway.api.router import get_router

LOG = logging.getLogger("test.failure_log")


def test_every_failure_is_counted_but_not_every_one_is_logged(caplog):
    where = f"head move {uuid.uuid4()}"
    with caplog.at_level(logging.WARNING, logger=LOG.name):
        for _ in range(5):
            note_failure(where, OSError("no route"), LOG)
        note_failure(where, OSError("again"), LOG, repeat_s=0.0)
    assert failure_counts()[where] == {"count": 6, "last_error": "again"}
    assert len(caplog.records) == 2


def test_gateway_status_shows_the_counts():
    where = f"ears {uuid.uuid4()}"
    note_failure(where, "HTTP 400", LOG)
    app = FastAPI()
    app.include_router(get_router({}, {}))
    assert TestClient(app).get("/status").json()["failures"][where]["count"] == 1
