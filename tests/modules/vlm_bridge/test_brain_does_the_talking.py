"""The camera module reports what it sees; greeting and warning are the brain's business unless configured otherwise."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.vlm_bridge.services.people_watch import PeopleWatch
from modules.vlm_bridge.services.processor_identity_events import ProcessorIdentityEventsMixin


@pytest.mark.parametrize("speaks_itself,lines", [(False, 0), (True, 2)])
def test_who_speaks(speaks_itself, lines):
    camera = ProcessorIdentityEventsMixin()
    said, published = [], []
    camera.config = {"vision": {"speaks_itself": speaks_itself, "alerts": {"classes": ["knife"]}}}
    camera.mode_flags, camera._last_person_greet, camera.last_alert_announcement = {}, {}, 0.0
    camera.memory = SimpleNamespace(append_chat=lambda *_a, **_k: None)
    owner = SimpleNamespace(person_id="1", name="Emir", recognition_level=5, relationship="owner", seen_count=9)
    camera.event_bus = SimpleNamespace(publish=lambda event, _payload: published.append(event))
    watch = PeopleWatch(identity=SimpleNamespace(recognize=lambda **_k: owner), publish=camera.event_bus.publish)
    watch.told([{"name": "Emir", "confidence": 0.9, "bbox": [10, 10, 60, 80]}])
    camera._send_tts, camera._emit_emotion, camera._ollama_followup = said.append, lambda _e: None, lambda _n: None
    camera._handle_person_interactions(watch.results())
    camera._evaluate_alerts([{"label": "knife", "distance_m": 0.5}])
    assert published == ["person_seen", "owner_seen", "hazard_detected"]
    assert len(said) == lines
