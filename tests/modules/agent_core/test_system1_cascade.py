import pytest

from modules.agent_core.services.system1_engine import System1Engine
from modules.agent_core.services.system1_cascade import System1CascadeEngine


@pytest.fixture
def cascade_engine():
    System1Engine._instance = None
    System1CascadeEngine._instance = None
    cfg = {
        "tri_layer": {"system1": {"backend": "cascade", "enabled": True, "embed": {"enabled": False}}}
    }
    engine = System1Engine.get_instance(cfg)
    yield engine
    System1CascadeEngine._instance = None


def test_factory_returns_cascade(cascade_engine):
    assert type(cascade_engine).__name__ == "System1CascadeEngine"
    assert cascade_engine.engine is System1Engine.get_instance(rules_only_config(), raw=True)


def rules_only_config():
    return {"tri_layer": {"system1": {"backend": "rules"}}}


def test_rules_tier_short_circuits(cascade_engine):
    decision = cascade_engine.decide("hemen dur")
    assert decision is not None
    assert (decision.raw_answers or {}).get("backend") == "rules"
    assert decision.target_module == "emergency_stop"


def test_should_fast_path_direct_and_emergency(cascade_engine):
    ok, _ = cascade_engine.should_fast_path("hemen dur")
    assert ok is True
    ok, _ = cascade_engine.should_fast_path("ışığı kırmızı yap")
    assert ok is True
    ok, _ = cascade_engine.should_fast_path("bugün hava nasıl güzel")
    assert ok is False


def test_filler_and_affect_delegate(cascade_engine):
    assert cascade_engine.get_fast_ack("tr")
    reaction = cascade_engine.get_affective_reaction("praise")
    assert reaction["emotion"] == "joy"


def test_backend_switch_without_cascade():
    System1Engine._instance = None
    System1CascadeEngine._instance = None
    cfg = {"tri_layer": {"system1": {"backend": "rules"}}}
    engine = System1Engine.get_instance(cfg)
    assert type(engine).__name__ == "System1Engine"
    System1CascadeEngine._instance = None


def test_onnx_semantic_router_indirect_turkish_and_affect():
    from modules.agent_core.services.system1_embed import System1EmbedEngine

    eng = System1EmbedEngine.get_instance()
    if not eng.is_available:
        pytest.skip("ONNX model not available")

    # Indirect lighting request
    d_dark = eng.decide("ortam zifiri karanlık hiçbir şey göremiyorum")
    assert d_dark is not None
    assert d_dark.target_module == "neopixel"
    assert d_dark.is_direct_command is True

    # Indirect collision hazard -> emergency_stop
    d_wall = eng.decide("önünde duvar var dikkat et")
    assert d_wall is not None
    assert d_wall.target_module == "emergency_stop"
    assert d_wall.is_direct_command is True
    assert d_wall.is_emergency is True

    # Indirect head/motor orientation
    d_sound = eng.decide("sol taraftan bir tıkırtı geldi oraya bak")
    assert d_sound is not None
    assert d_sound.target_module == "arduino_serial"
    assert d_sound.is_direct_command is True

    # Indirect camera inspection
    d_cam = eng.decide("masanın üstünde ne var kontrol et")
    assert d_cam is not None
    assert d_cam.target_module == "camera"
    assert d_cam.suggested_tool == "ask_vlm_about_scene"
    assert d_cam.is_direct_command is False  # it looks, then the language model answers

    # Semantic affect classification (disgust & joy)
    d_disgust = eng.decide("midem bulandı çok iğrenç kokuyor")
    assert d_disgust is not None
    assert d_disgust.affective_event == "disgust"
    assert d_disgust.is_direct_command is False

    d_joy = eng.decide("içim kıpır kıpır harika bir gün")
    assert d_joy is not None
    assert d_joy.affective_event == "joy"
    assert d_joy.is_direct_command is False


def test_shared_singleton_embed_engine():
    from modules.agent_core.services.system1_embed import System1EmbedEngine

    System1Engine._instance = None
    System1CascadeEngine._instance = None
    cfg = {
        "tri_layer": {"system1": {"backend": "cascade", "enabled": True, "embed": {"enabled": True}}}
    }
    cascade = System1Engine.get_instance(cfg)
    assert cascade.embed is System1EmbedEngine.get_instance()
    System1CascadeEngine._instance = None


def test_indirect_turkish_action_hints():
    from modules.agent_core.services.system1_embed import System1EmbedEngine

    eng = System1EmbedEngine.get_instance()
    if not eng.is_available:
        pytest.skip("ONNX model not available")

    d_dark = eng.decide("ortam zifiri karanlık hiçbir şey göremiyorum")
    assert d_dark is not None
    hint = (d_dark.raw_answers or {}).get("action_hint")
    assert hint == {"tool": "set_lights", "color": "white", "effect": "SOLID"}

    d_left = eng.decide("sol taraftan bir tıkırtı geldi oraya bak")
    assert d_left is not None
    hint_left = (d_left.raw_answers or {}).get("action_hint")
    assert hint_left == {"tool": "move_head", "direction": "left"}


def test_turkish_semantic_index_inflection_matching():
    from modules.agent_core.services.semantic_index import rank

    docs = [
        "Bugün hava oldukça güneşli ve sıcak.",
        "Gözlüklerimi mutfak masasının üstüne bıraktım.",
        "Kitapları üst rafa dizdim.",
    ]
    # "gözlüğüm" (inflected with consonant softening k->ğ) must match "Gözlüklerimi..."
    hits = rank("Gözlüğüm nerede?", docs, top_k=1)
    assert hits and hits[0][0] == 1

    # "kitabım" (inflected with consonant softening p->b) must match "Kitapları..."
    hits_book = rank("Kitabım hangi rafta?", docs, top_k=1)
    assert hits_book and hits_book[0][0] == 2


def test_turkish_sov_preference_and_fact_extraction():
    from modules.cognitive_memory.services.preference_learner import PreferenceLearner

    learner = PreferenceLearner()
    prefs = learner.extract_preferences("Türk kahvesini çok seviyorum. Gürültüyü hiç sevmiyorum.")
    assert any("kahve" in x for x in prefs["likes"])
    assert any("gürültü" in x for x in prefs["dislikes"])

    facts = learner.extract_facts("Benim adım Emir, kedimin adı Pamuk ve Ankara'da yaşıyorum.")
    assert "user name is Emir" in facts
    assert "user has a pet named Pamuk" in facts
    assert "user lives in Ankara" in facts


def test_chat_rag_zero_keyword_overlap_semantic_recall(tmp_path):
    from modules.cognitive_memory.services.chat_rag import ChatRAG
    from modules.agent_core.services.system1_embed import System1EmbedEngine

    eng = System1EmbedEngine.get_instance()
    if not eng.is_available:
        pytest.skip("ONNX model not available")

    rag = ChatRAG({"enabled": True, "db_path": str(tmp_path / "rag.sqlite3")})
    rag.set_embedding_provider(eng.embed_vector)

    rag.ingest(person_id="emir", role="user", text="Hava bugün biraz rüzgarlı.")
    rag.ingest(person_id="emir", role="user", text="Kedimin adı Pamuk, bembeyaz bir İran kedisi.")
    rag.ingest(person_id="emir", role="user", text="Yarın saat 10'da toplantım var.")

    # Query uses inflected/synonym words ("Kedilerimden ismi neydi?") with zero exact FTS5 token match
    recalled = rag.recall("Kedilerimden ismi neydi?", person_id="emir", limit=2)
    assert recalled
    assert "Pamuk" in recalled[0]["text"]


def test_remember_fact_and_multi_store_search_memory(tmp_path, monkeypatch):
    from modules.agent_core.services.memory import EpisodicMemory
    from modules.agent_core.services.tools.social_tools import SocialToolsMixin

    class _DummyRegistry(SocialToolsMixin):
        def __init__(self, mem):
            self.memory = mem
            self.client = None

    reg = _DummyRegistry(EpisodicMemory(":memory:"))
    out = reg.remember_fact(
        fact="Yedek anahtar mavi çekmecenin içinde duruyor.",
        category="objects",
        subject="yedek_anahtar",
    )
    assert "Remembered" in out

    found = reg.search_memory("Yedek anahtar nerede?")
    assert "mavi çekmecenin" in found


def test_cascade_exposes_autonomy_sensor_and_router_attributes():
    from modules.agent_core.services.sensor_loop import SensorFeedbackLoop
    from modules.agent_core.services.tri_layer import TriLayerRouter, build_subagent_profiles
    from modules.autonomy.services.brain_parts.decision import DecisionMixin

    System1Engine._instance = None
    System1CascadeEngine._instance = None
    cfg = {
        "tri_layer": {
            "system1": {
                "backend": "cascade",
                "enabled": True,
                "confidence_threshold": 0.60,
                "embed": {"enabled": False},
                "urgency": {"high_threshold": 1.2, "sensor_boost_hz": 10.0, "sensor_boost_hold_s": 12.0},
            },
        }
    }
    cascade = System1Engine.get_instance(cfg)
    assert cascade.is_available is True
    assert cascade._is_available is True
    assert cascade.high_urgency_threshold == 1.2
    assert cascade.sensor_boost_hz == 10.0
    assert cascade.sensor_boost_hold_s == 12.0

    dec = cascade.decide("hemen robot dur")
    assert dec is not None
    assert cascade._last_decision is dec

    loop = SensorFeedbackLoop(world_state=None, poll_hz=2.0, system1_engine=cascade)
    assert loop._current_loop_interval() == 0.1

    router = TriLayerRouter(profiles=build_subagent_profiles(), max_subagents=2, system1_engine=cascade)
    assert router.route("bana yağmurlu bir robot resmi çiz") and "display" in router.route("bana yağmurlu bir robot resmi çiz")

    # DecisionMixin._think_system1_reflexes must not skip System1CascadeEngine
    dm = DecisionMixin()
    dm.system1_engine = cascade
    dm.state = {"last_speech_text": "robot dur"}
    dm.scene_register = None
    dm.config = cfg
    stops = []
    dm.client = type("C", (), {"stop_motion": lambda _s: stops.append(True) or True})()
    dm.mood = type("M", (), {"modify": lambda *_a: None, "satisfy_need": lambda *_a: None})()
    dm.memory = type("Mem", (), {"add_event": lambda *_a: None})()
    dm._think_system1_reflexes()
    assert dm.state.get("system1_last_target") == "emergency_stop"
    assert stops == [True]
    System1CascadeEngine._instance = None


def test_what_the_camera_shows_does_not_reach_the_fast_decision():
    """Measured: with the scene added to the words, "müziği durdur" was read as an emergency stop."""
    import inspect

    for engine in (System1CascadeEngine, System1Engine):
        for decide in (engine.decide_with_context, engine.should_fast_path):
            assert "visual_context" not in inspect.signature(decide).parameters


def test_embed_singleton_applies_late_config_before_load():
    from modules.agent_core.services.system1_embed import System1EmbedEngine

    orig = System1EmbedEngine._instance
    System1EmbedEngine._instance = None
    try:
        eng_default = System1EmbedEngine.get_instance()
        assert eng_default.threshold_module == 0.55
        eng_cfg = System1EmbedEngine.get_instance({"threshold_module": 0.48, "model_path": "models/multilingual-e5-small"})
        assert eng_cfg is eng_default
        assert eng_cfg.threshold_module == 0.48
    finally:
        System1EmbedEngine._instance = orig


