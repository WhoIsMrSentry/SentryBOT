from __future__ import annotations

from types import SimpleNamespace

from modules.autonomy.services.brain import AutonomyBrain


class _OfflineClient:
    def __init__(self):
        self.spoken = []
        self.events = []
        self.chat_called = 0

    def get_speech_direction(self):
        return None

    def get_last_speech(self):
        return None

    def is_service_available(self, service):
        return False

    def push_interaction_event(self, event_type, data=None):
        self.events.append((event_type, data))

    def speak(self, text, tone=None, engine=None, language=None):
        self.spoken.append(text)
        return {"ok": True}

    def queue_action(self, action_type, priority=50, payload=None, source="test", ttl_ms=5000):
        if action_type == "speak" and payload and payload.get("text"):
            self.spoken.append(payload["text"])
        return {"ok": True}

    def chat_line(self, prompt, language):
        return self.chat(prompt, response_lang=language)

    def chat(self, query, apply_actions: bool = False, source_lang=None, response_lang=None):
        self.chat_called += 1
        return {"answer": "should-not-happen"}

    def chat_rag(self, query, apply_actions: bool = False):
        self.chat_called += 1
        return {"answer": "should-not-happen"}



def test_offline_fallback_replies_without_llm_call(caplog):
    cfg = {
        "defaults": {"loop_interval_ms": 200},
        "llm": {"enabled": True},
        "offline_mode": {
            "enabled": True,
            "availability_ttl_s": 1,
            "fallback_replies": ["Yerel mod cevap"],
        },
        "owner": {"enabled": False},
    }
    brain = AutonomyBrain(cfg)
    brain.agent = None  # with it the simple things still work: tests/modules/agent_core/test_basic_commands.py
    client = _OfflineClient()
    brain.client = client

    brain._react_to_speech("Bu nedir?")

    assert client.chat_called == 0
    assert client.spoken and client.spoken[-1] == "Yerel mod cevap"
    assert "No answer from the model" in caplog.text
    assert any(evt[0] == "autonomy.offline" for evt in client.events)


def test_offline_fallback_prefers_persona_replies():
    cfg = {
        "defaults": {"loop_interval_ms": 200, "mood": {"initial_happiness": 90, "initial_energy": 80, "decay_rate": 0.0}},
        "llm": {"enabled": True},
        "offline_mode": {
            "enabled": True,
            "availability_ttl_s": 1,
            "fallback_replies": ["Genel cevap"],
            "persona_replies": {"joy": ["Mutlu yerel cevap"], "neutral": ["Notr yerel cevap"]},
        },
        "owner": {"enabled": False},
    }
    brain = AutonomyBrain(cfg)
    brain.agent = None  # with it the simple things still work: tests/modules/agent_core/test_basic_commands.py
    client = _OfflineClient()
    brain.client = client

    brain._react_to_speech("Merhaba")

    assert client.spoken and client.spoken[-1] == "Mutlu yerel cevap"


def test_offline_contextual_replies_override_persona_pool():
    cfg = {
        "defaults": {"loop_interval_ms": 200, "mood": {"initial_happiness": 90, "initial_energy": 80, "decay_rate": 0.0}},
        "llm": {"enabled": True},
        "offline_mode": {
            "enabled": True,
            "contextual_replies": {"question": ["Soru odakli yerel cevap"]},
            "persona_replies": {"joy": ["Mutlu yerel cevap"]},
        },
        "owner": {"enabled": False},
    }
    brain = AutonomyBrain(cfg)
    brain.agent = None  # with it the simple things still work: tests/modules/agent_core/test_basic_commands.py
    client = _OfflineClient()
    brain.client = client

    brain._react_to_speech("Bu ne?")

    assert client.spoken and client.spoken[-1] == "Soru odakli yerel cevap"


def test_the_agent_finds_out_by_itself_that_the_model_is_gone():
    brain = AutonomyBrain({"offline_mode": {"enabled": True, "fallback_replies": ["Yerel mod cevap"]}, "owner": {"enabled": False}})
    client = brain.client = _OfflineClient()
    asked = []
    brain.agent = SimpleNamespace(
        speech_arbiter=SimpleNamespace(_speak_fn=True, enqueue_final=lambda text, **_kw: client.spoken.append(text)),
        step=lambda text, **_kw: asked.append(text) or {"text": "Saat 16:30.", "actions": []},
    )
    brain._react_to_speech("saat kaç")
    assert client.spoken == ["Saat 16:30."] and asked and client.chat_called == 0

    brain.agent.step = lambda text, **_kw: {"ok": False, "error": "ollama_unavailable", "text": "Bilgisayarıma ulaşamıyorum."}
    brain._react_to_speech("Atatürk kimdir")
    assert client.spoken[-1] == "Bilgisayarıma ulaşamıyorum." and ("autonomy.offline", {"service": "ollama"}) in client.events


def test_an_answer_about_something_forgotten_is_not_kept():
    brain = AutonomyBrain({"owner": {"enabled": False}})
    client = brain.client = _OfflineClient()
    brain.agent = SimpleNamespace(
        speech_arbiter=SimpleNamespace(_speak_fn=True, enqueue_final=lambda text, **_kw: client.spoken.append(text)),
        step=lambda text, **_kw: {"text": "Kahveyi unuttum.", "actions": [], "forgot": True},
    )
    brain.memory.add_event("User said: kahveyi sütsüz içerim")
    brain._react_to_speech("kahveyi unut")
    assert client.spoken == ["Kahveyi unuttum."] and "kahve" not in str(list(brain.memory.events)).lower()
