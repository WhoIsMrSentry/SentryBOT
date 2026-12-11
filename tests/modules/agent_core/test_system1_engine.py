from typing import Optional

from modules.agent_core.services.system1_engine import System1Decision, System1Engine
from modules.agent_core.services.tri_layer import TriLayerRouter, build_subagent_profiles


def _fresh_engine(**kwargs) -> System1Engine:
    """Create a fresh System1Engine instance (bypasses singleton for test isolation)."""
    defaults = {"enabled": True, "confidence_threshold": 0.60}
    defaults.update(kwargs)
    return System1Engine(**defaults)


def _make_decision(**overrides) -> System1Decision:
    base = dict(
        target_module="neopixel",
        module_confidence=0.95,
        is_direct_command=True,
        direct_confidence=0.98,
        affective_event="neutral",
        affect_confidence=0.90,
        urgency_score=1.2,
        urgency_confidence=0.85,
        inference_ms=5.0,
    )
    base.update(overrides)
    return System1Decision(**base)


def _stub_rules(monkeypatch, decision: Optional[System1Decision], seen: Optional[list] = None):
    def _fake_classify(text: str, **_kwargs):
        if seen is not None:
            seen.append(text)
        return _make_decision(**{
            "target_module": decision.target_module,
            "module_confidence": decision.module_confidence,
            "is_direct_command": decision.is_direct_command,
            "direct_confidence": decision.direct_confidence,
            "affective_event": decision.affective_event,
            "affect_confidence": decision.affect_confidence,
            "urgency_score": decision.urgency_score,
            "urgency_confidence": decision.urgency_confidence,
            "inference_ms": decision.inference_ms,
            "suggested_tool": decision.suggested_tool,
        }) if decision is not None else None

    monkeypatch.setattr("modules.agent_core.services.system1_rules.classify", _fake_classify)


# --- System1Decision dataclass tests ---

def test_system1_decision_properties():
    decision = System1Decision(
        target_module="emergency_stop",
        module_confidence=0.95,
        is_direct_command=True,
        direct_confidence=0.99,
        affective_event="neutral",
        affect_confidence=0.90,
        urgency_score=2.8,
        urgency_confidence=0.92,
        inference_ms=35.2,
    )
    assert decision.is_emergency is True
    assert decision.is_direct_command is True
    assert decision.target_module == "emergency_stop"


def test_system1_decision_not_emergency():
    decision = System1Decision(
        target_module="speak",
        module_confidence=0.80,
        is_direct_command=True,
        direct_confidence=0.85,
        affective_event="neutral",
        affect_confidence=0.90,
        urgency_score=0.5,
        urgency_confidence=0.70,
        inference_ms=12.0,
    )
    assert decision.is_emergency is False


def test_system1_decision_uses_configured_emergency_threshold():
    decision = System1Decision(
        target_module="arduino_serial",
        module_confidence=0.9,
        is_direct_command=True,
        direct_confidence=0.9,
        affective_event="neutral",
        affect_confidence=0.9,
        urgency_score=2.2,
        urgency_confidence=0.9,
        inference_ms=1.0,
        emergency_threshold=2.5,
    )
    assert decision.is_emergency is False


def test_low_confidence_lights_off_false_positive_is_not_emergency():
    decision = System1Decision(
        target_module="emergency_stop",
        module_confidence=0.8273,
        is_direct_command=True,
        direct_confidence=0.8297,
        affective_event="neutral",
        affect_confidence=0.5,
        urgency_score=2.059,
        urgency_confidence=0.541,
        inference_ms=30.0,
    )

    assert decision.is_emergency is False


def test_confident_direct_emergency_target_works_with_low_score_confidence():
    decision = System1Decision(
        target_module="emergency_stop",
        module_confidence=0.934,
        is_direct_command=True,
        direct_confidence=0.9818,
        affective_event="neutral",
        affect_confidence=0.5,
        urgency_score=2.2406,
        urgency_confidence=0.1849,
        inference_ms=30.0,
    )

    assert decision.is_emergency is True


# --- Filler and acknowledgment tests ---

def test_system1_engine_instant_fillers_and_acks():
    engine = _fresh_engine()
    filler_tr = engine.get_instant_filler("tr")
    assert isinstance(filler_tr, str) and len(filler_tr) > 0

    filler_again = engine.get_instant_filler("tr")
    assert filler_again == ""

    engine._last_filler_ts = 0.0
    filler_en = engine.get_instant_filler("en")
    assert isinstance(filler_en, str) and len(filler_en) > 0

    ack_tr = engine.get_fast_ack("tr")
    ack_en = engine.get_fast_ack("en")
    assert isinstance(ack_tr, str) and len(ack_tr) > 0
    assert isinstance(ack_en, str) and len(ack_en) > 0


def test_filler_disabled():
    engine = _fresh_engine(system1_cfg={"filler": {"enabled": False}})
    filler = engine.get_instant_filler("tr")
    assert filler == ""


def test_filler_with_affect_mood_aware():
    engine = _fresh_engine()
    filler_joy = engine.get_filler_with_affect("tr", mood="joy")
    assert isinstance(filler_joy, str) and len(filler_joy) > 0

    engine._last_filler_ts = 0.0
    filler_anger = engine.get_filler_with_affect("tr", mood="anger")
    assert isinstance(filler_anger, str) and len(filler_anger) > 0

    engine._last_filler_ts = 0.0
    filler_sad = engine.get_filler_with_affect("en", mood="sadness")
    assert isinstance(filler_sad, str) and len(filler_sad) > 0

    engine._last_filler_ts = 0.0
    filler_fear = engine.get_filler_with_affect("tr", mood="fear")
    assert isinstance(filler_fear, str) and len(filler_fear) > 0


# --- Affective reactions ---

def test_system1_engine_affective_reactions():
    engine = _fresh_engine()
    praise = engine.get_affective_reaction("user_praise")
    assert praise["face"] == "happy"
    assert praise["emotion"] == "joy"
    assert "led_mode" in praise
    assert "body_pose" in praise

    rude = engine.get_affective_reaction("user_rude")
    assert rude["face"] == "sad"
    assert rude["emotion"] == "sorrow"

    neutral = engine.get_affective_reaction("neutral")
    assert neutral["face"] == "neutral"
    assert neutral["led_mode"] == "static"


# --- Decision and fast-path tests ---

def test_system1_engine_decide_and_fast_path():
    engine = _fresh_engine()

    decision = engine.decide("ışıkları mavi yap")
    assert decision is not None
    assert decision.target_module == "neopixel"
    assert decision.is_direct_command is True
    assert decision.suggested_tool == "set_lights"

    is_fast, dec = engine.should_fast_path("ışıkları mavi yap")
    assert is_fast is True
    assert dec is not None


def test_should_fast_path_uses_world_and_visual_context(monkeypatch):
    seen = []
    _stub_rules(monkeypatch, _make_decision(), seen=seen)
    engine = _fresh_engine()

    is_fast, decision = engine.should_fast_path(
        "ışığı değiştir",
        world_state={"battery_percent": 12},
        visual_context="masa üzerinde laptop",
    )

    assert is_fast is True
    assert decision is not None
    assert decision.urgency_score >= engine.high_urgency_threshold
    assert seen and "Sahne: masa üzerinde laptop" in seen[-1]


def test_emergency_decision_qualifies_for_fast_path():
    engine = _fresh_engine()
    fast, decision = engine.should_fast_path("hemen dur")
    assert fast is True
    assert decision is not None and decision.is_emergency


def test_confident_direct_hardware_command_qualifies_for_fast_path():
    engine = _fresh_engine()
    fast, decision = engine.should_fast_path("Işıkları kırmızı yap")
    assert fast is True
    assert decision is not None and decision.is_direct_command


def test_normal_conversation_stays_on_system_two_path(monkeypatch):
    _stub_rules(
        monkeypatch,
        _make_decision(
            target_module="system2_chat",
            module_confidence=0.95,
            is_direct_command=False,
            direct_confidence=0.96,
            urgency_score=0.1,
            urgency_confidence=0.9,
        ),
    )
    fast, decision = _fresh_engine().should_fast_path("Neden gökyüzü mavi?")
    assert fast is False
    assert decision is not None and not decision.is_direct_command


def test_decide_with_context_adjusts_urgency(monkeypatch):
    _stub_rules(
        monkeypatch,
        _make_decision(
            target_module="speak",
            module_confidence=0.80,
            is_direct_command=False,
            direct_confidence=0.75,
            urgency_score=0.5,
            urgency_confidence=0.70,
        ),
    )
    engine = _fresh_engine()

    decision = engine.decide_with_context(
        "naber dostum",
        world_state={"battery_percent": 10},
    )
    assert decision is not None
    assert decision.urgency_score >= engine.high_urgency_threshold


def test_decide_with_context_visual_enrichment(monkeypatch):
    seen = []
    _stub_rules(monkeypatch, _make_decision(), seen=seen)
    engine = _fresh_engine()

    decision = engine.decide_with_context(
        "ışıkları değiştir",
        visual_context="2 kişi, masa, laptop",
    )
    assert decision is not None
    assert seen and "Sahne:" in seen[-1]


def test_decide_with_context_follow_active_boosts_camera(monkeypatch):
    _stub_rules(
        monkeypatch,
        _make_decision(
            target_module="camera",
            module_confidence=0.60,
            is_direct_command=False,
            direct_confidence=0.75,
            urgency_score=0.5,
            urgency_confidence=0.70,
        ),
    )
    engine = _fresh_engine()

    decision = engine.decide_with_context(
        "etrafa bak",
        world_state={"follow_active": True},
    )
    assert decision is not None
    assert decision.module_confidence > 0.60


# --- Telemetry tests ---

def test_telemetry_tracking():
    engine = _fresh_engine()
    engine.decide("ışıkları kırmızı yap")
    engine.decide("ışıkları mavi yap")

    telemetry = engine.get_telemetry()
    assert telemetry["decision_count"] == 2
    assert telemetry["avg_inference_ms"] >= 0.0
    assert len(telemetry["last_decisions"]) == 2
    assert telemetry["last_target"] == "neopixel"
    assert telemetry["available"] is True
    assert telemetry["enabled"] is True


def test_last_decision_tracked():
    engine = _fresh_engine()
    engine.decide("ışıkları mavi yap")
    assert engine._last_decision is not None
    assert engine._last_decision.target_module == "neopixel"


# --- Urgency gate tests ---

def test_is_urgent_and_emergency():
    engine = _fresh_engine()

    assert engine.is_urgent() is False
    assert engine.is_emergency_decision() is False

    high_urg = System1Decision(
        target_module="speak", module_confidence=0.80,
        is_direct_command=False, direct_confidence=0.50,
        affective_event="neutral", affect_confidence=0.90,
        urgency_score=1.8, urgency_confidence=0.85, inference_ms=10.0,
    )
    assert engine.is_urgent(high_urg) is True
    assert engine.is_emergency_decision(high_urg) is False

    emergency = System1Decision(
        target_module="emergency_stop", module_confidence=0.95,
        is_direct_command=True, direct_confidence=0.99,
        affective_event="neutral", affect_confidence=0.90,
        urgency_score=2.5, urgency_confidence=0.92, inference_ms=8.0,
    )
    assert engine.is_urgent(emergency) is True
    assert engine.is_emergency_decision(emergency) is True


def test_low_confidence_high_urgency_chat_is_not_urgent_or_emergency():
    engine = _fresh_engine()
    decision = System1Decision(
        target_module="speak",
        module_confidence=0.50,
        is_direct_command=False,
        direct_confidence=0.59,
        affective_event="neutral",
        affect_confidence=0.5,
        urgency_score=2.4434,
        urgency_confidence=0.2844,
        inference_ms=30.0,
    )

    assert engine.is_urgent(decision) is False
    assert engine.is_emergency_decision(decision) is False
    assert engine.get_mood_deltas(decision) == {}


# --- Mood deltas tests ---

def test_get_mood_deltas_praise():
    engine = _fresh_engine()
    decision = System1Decision(
        target_module="system2_chat", module_confidence=0.80,
        is_direct_command=False, direct_confidence=0.40,
        affective_event="user_praise", affect_confidence=0.92,
        urgency_score=0.5, urgency_confidence=0.70, inference_ms=15.0,
    )
    deltas = engine.get_mood_deltas(decision)
    assert deltas["happiness"] > 0
    assert deltas["anger"] < 0
    assert "social_satisfy" in deltas


def test_get_mood_deltas_emergency():
    engine = _fresh_engine()
    decision = System1Decision(
        target_module="emergency_stop", module_confidence=0.95,
        is_direct_command=True, direct_confidence=0.99,
        affective_event="neutral", affect_confidence=0.90,
        urgency_score=2.5, urgency_confidence=0.92, inference_ms=8.0,
    )
    deltas = engine.get_mood_deltas(decision)
    assert deltas.get("fear", 0) > 0
    assert deltas.get("energy", 0) < 0
    assert "stimulation_satisfy" in deltas


def test_get_mood_deltas_empty_without_decision():
    engine = _fresh_engine()
    deltas = engine.get_mood_deltas()
    assert deltas == {}


# --- Config-driven settings tests ---

def test_config_driven_thresholds():
    cfg = {
        "fast_path": {"enabled": False},
        "urgency": {
            "emergency_threshold": 3.0,
            "high_threshold": 2.0,
            "high_confidence_threshold": 0.7,
            "emergency_target_confidence_threshold": 0.94,
            "emergency_direct_confidence_threshold": 0.85,
            "emergency_urgency_confidence_threshold": 0.92,
        },
        "filler": {"cooldown_s": 5.0, "mood_aware": False},
        "affective": {"mood_impact_scale": 0.5},
    }
    engine = _fresh_engine(system1_cfg=cfg)
    assert engine.fast_path_enabled is False
    assert engine.emergency_threshold == 3.0
    assert engine.high_urgency_threshold == 2.0
    assert engine.high_urgency_confidence_threshold == 0.7
    assert engine.emergency_target_confidence_threshold == 0.94
    assert engine.emergency_direct_confidence_threshold == 0.85
    assert engine.emergency_urgency_confidence_threshold == 0.92
    assert engine.filler_cooldown_s == 5.0
    assert engine.filler_mood_aware is False
    assert engine.mood_impact_scale == 0.5


def test_fast_path_disabled_returns_false():
    cfg = {"fast_path": {"enabled": False}}
    engine = _fresh_engine(system1_cfg=cfg)
    is_fast, _ = engine.should_fast_path("ışıkları mavi yap")
    assert is_fast is False


def test_system1_emergency_threshold_is_configured_on_decision(monkeypatch):
    _stub_rules(
        monkeypatch,
        _make_decision(
            target_module="arduino_serial",
            module_confidence=0.95,
            direct_confidence=0.95,
            urgency_score=2.2,
            urgency_confidence=0.9,
        ),
    )
    engine = _fresh_engine(system1_cfg={"urgency": {"emergency_threshold": 2.5}})

    decision = engine.decide("dur")
    assert decision is not None
    assert decision.is_emergency is False


# --- TriLayerRouter integration ---

def test_tri_layer_router_with_system1_integration():
    profiles = build_subagent_profiles()
    engine = _fresh_engine()

    router = TriLayerRouter(
        profiles=profiles,
        max_subagents=2,
        default_modules=("autonomy", "agent_core"),
        system1_engine=engine,
    )

    routed = router.route("kafanı hafifçe sağa çevir")
    assert "arduino_serial" in routed


def test_system1_engine_extended_affect_palettes():
    engine = _fresh_engine()
    for affect, expected_face in [
        ("anger", "angry"),
        ("disgust", "disgusted"),
        ("joy", "happy"),
        ("fear", "fear"),
        ("curiosity", "curious"),
        ("sadness", "sad"),
    ]:
        reaction = engine.get_affective_reaction(affect)
        assert reaction["face"] == expected_face
        assert reaction["emotion"] in {affect, "joy", "anger", "disgust", "fear", "curiosity", "sorrow"}
        assert reaction["led_color"].startswith("#")
        assert "led_mode" in reaction
        assert "body_pose" in reaction


def test_system1_engine_disgust_urgency_intensity():
    engine = _fresh_engine()
    mild_rx = engine.get_affective_reaction("disgust", urgency=0.5)
    assert mild_rx["emotion"] == "disgust"
    assert mild_rx["led_color"] in engine.palettes["disgust"]["mild"]

    intense_rx = engine.get_affective_reaction("disgust", urgency=2.0)
    assert intense_rx["emotion"] == "disgust"
    assert intense_rx["led_color"] in engine.palettes["disgust"]["intense"]
