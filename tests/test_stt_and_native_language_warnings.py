"""Regression tests for STT TR/EN disambiguation and native-language warning/fallback routing."""
from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.agent_core.services.action_arbiter import ActionRequest
from modules.agent_core.services.agent import AgentOrchestrator
from modules.agent_core.services.agent_handlers import register_default_action_handlers
from modules.agent_core.services.progress import ProgressManager
from modules.agent_core.services.speech_arbiter import SpeechArbiter
from modules.agent_core.services.world_state import WorldState
from modules.autonomy.services.brain import AutonomyBrain
from modules.autonomy.services.companion_lines import CompanionLineGenerator
from modules.autonomy.services.proactive_planner import ProactivePlanner
from modules.common.persona_scope import set_active_persona
from modules.voice.speak.services.lang_detect import detect_text_language
from modules.voice.speech.services import online_stt


def test_online_stt_multilang_real_log_tr_en_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        online_stt,
        "sr",
        SimpleNamespace(AudioData=lambda pcm, sample_rate=16000, sample_width=2: (pcm, sample_rate, sample_width)),
    )
    monkeypatch.setattr(online_stt, "_recognizer", object())

    cases = (
        ("Turn on lazer", "turn on laser", "turn on laser", "en"),
        ("Turn on later", "turn on laser", "turn on laser", "en"),
        ("Turn on lady", "turn on laser", "turn on laser", "en"),
        ("Turnam lazer", "turn on laser", "turn on laser", "en"),
        ("goodbye", "goodbye", "goodbye", "en"),
        ("Give", "give", "give", "en"),
        ("Kapanı çevir", "open the chair", "Kapanı çevir", "tr"),
        ("lazeri aç", "laser arch", "lazeri aç", "tr"),
        ("girmeyen not", "Gmail notes", "girmeyen not", "tr"),
    )

    for tr_cand, en_cand, exp_text, exp_lang in cases:
        def _fake(_audio, tag: str, tr_t=tr_cand, en_t=en_cand):
            return (tr_t, tag) if tag.startswith("tr") else (en_t, tag)

        monkeypatch.setattr(online_stt, "transcribe_single_language", _fake)
        text, lang = online_stt.transcribe_google_multilang(
            b"\x01\x00" * 2000,
            languages=["tr", "en"],
            default_lang="tr",
        )
        assert lang == exp_lang, f"Expected lang={exp_lang!r} for ({tr_cand!r}, {en_cand!r}), got {lang!r} ({text!r})"
        assert text.lower() == exp_text.lower()

    assert detect_text_language("turn on laser", default="tr") == "en"
    assert detect_text_language("girmeyen not", default="tr") == "tr"


def test_agent_core_respects_effective_language_for_warnings_and_stop_fallback(tmp_path: Path) -> None:
    ag = object.__new__(AgentOrchestrator)
    ag.config = {"agent": {}, "llm": {"provider": "ollama"}, "progress": {}}
    ag.llm_provider = "ollama"
    ag.provider_client = None
    ag.provider_name = "ollama"
    ag.ollama_client = MagicMock()
    ag.ollama_base_url = "http://127.0.0.1:11434"
    ag._ollama_unavailable_until = 0.0
    ag._ollama_unavailable_reason = ""
    ag._ollama_probe_ok_until = 0.0
    ag.clm_fallback_enabled = False
    ag.clm_fallback_model = ""
    ag.fallback_on_error = False
    ag.ollama_think = False
    ag.ollama_keep_alive = -1
    ag.temperature = 0.1
    ag.num_ctx = 2048
    ag.chat_num_predict = 128
    ag.max_steps = 3
    ag.fast_path_enabled = False
    ag.fast_path_max_chars = 10
    ag.fast_path_num_predict = 64
    ag.fast_path_max_steps = 2
    ag.tri_layer_enabled = False
    ag.persona_system_prompt = "Bot"
    ag.chat_history = []
    ag.max_history = 10
    ag._history_lock = threading.RLock()
    ag._turn_state_lock = threading.RLock()
    ag.last_routed_subagents = []
    ag.world_state = WorldState()
    ag.memory = MagicMock()
    ag.memory_consolidator = MagicMock()
    ag.progress_manager = ProgressManager()
    ag.speech_arbiter = SpeechArbiter()
    ag.translator = None
    ag._active_progress_token = ""
    ag._active_system1_request_id = ""
    ag._active_response_language = "en"
    ag._persona_response_language = "en"
    ag.tool_registry = MagicMock()
    ag.tool_registry.get_tool_schema.return_value = []
    ag.tool_registry.get_tool_names.return_value = ["describe_scene"]
    ag.tool_registry.execute.return_value = "Error: scene unavailable"

    class _AbortRecovery:
        def handle(self, *_a, **_k):
            return "Error: aborted", {"recovery": None, "failure": "fatal"}, True

    ag._native_tool_recovery_factory = lambda goal_id="": _AbortRecovery()
    ag._chat_maybe_stream = lambda *_a, **_k: {
        "message": {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"function": {"name": "describe_scene", "arguments": {}}}],
        }
    }

    reply_en, _steps = ag._run_native_history_loop(
        "sentry:latest",
        [{"role": "user", "content": "open the chair"}],
        actions_out=[],
        max_steps=2,
    )
    assert reply_en == "I stopped the action safely."

    ag._active_response_language = "tr"
    ag._persona_response_language = "tr"
    reply_tr, _ = ag._run_native_history_loop(
        "sentry:latest",
        [{"role": "user", "content": "etrafı anlat"}],
        actions_out=[],
        max_steps=2,
    )
    assert reply_tr == "İşlemi güvenli şekilde durdurdum."

    # Provider unavailable payload uses active response language instead of hardcoded TR
    ag._active_response_language = "en"
    ag._persona_response_language = "en"
    ag._probe_ollama_connectivity = lambda: "timeout"
    unavail = ag._check_provider_availability()
    assert unavail is not None
    assert unavail["text"] == "LLM provider is currently unreachable."

    # _run_turn_core passes effective persona language (en) to ProgressManager and System 1 filler even if input language is tr
    captured_langs: dict[str, str] = {}
    orig_new_req = ag.progress_manager.new_request

    def _capture_new_req(language: str = "tr") -> str:
        captured_langs["progress"] = language
        return orig_new_req(language=language)

    ag.progress_manager.new_request = _capture_new_req
    ag.system1_engine = SimpleNamespace(
        enabled=True,
        get_instant_filler=lambda language="tr": captured_langs.__setitem__("filler", language) or "Checking...",
        decide=lambda *_a, **_k: None,
        get_affective_reaction=lambda *_a, **_k: {},
    )
    ag.system1_engine.should_fast_path = lambda *_a, **_k: (False, None)
    ag._persona_response_language = "en"
    ag._probe_ollama_connectivity = lambda: None
    ag._bind_speaker = lambda *_a, **_k: None
    ag._try_enter_turn = lambda *_a, **_k: True
    ag._exit_turn = lambda: None
    ag._prepare_turn_context = lambda *_a, **_k: (None, "", "sentry:latest")
    ag._finalize_turn_memory = lambda *_a, **_k: None
    ag._chat_maybe_stream = lambda *_a, **_k: {"message": {"role": "assistant", "content": "Done."}}
    ag._run_turn_core(
        "merhaba",
        bypass_cooldown=True,
        language="tr",
        speaker=None,
        native_tools=False,
        trace_id=None,
    )
    assert captured_langs["progress"] == "en"
    assert captured_langs["filler"] == "en"


def test_agent_notification_and_autonomy_warnings_respect_active_language() -> None:
    try:
        # Notification handler uses active English response language
        spoken_items: list[tuple[str, str]] = []
        fake_orch = SimpleNamespace(
            _gateway_base_url="http://127.0.0.1:8080",
            _action_http_timeout_s=1.0,
            autonomy_client=None,
            safety_filter=SimpleNamespace(),
            progress_manager=None,
            action_arbiter=MagicMock(),
            speech_arbiter=SimpleNamespace(
                enqueue=lambda **kw: spoken_items.append((kw["text"], kw.get("language", "")))
            ),
            _active_response_language="en",
            effective_tts_voice=lambda lang: "glados" if lang == "en" else None,
        )
        handlers_registered: dict[str, object] = {}
        fake_orch.action_arbiter.register_handler = lambda name, fn: handlers_registered.__setitem__(name, fn)
        register_default_action_handlers(fake_orch)
        notif_fn = handlers_registered["notification"]
        res = notif_fn(ActionRequest(type="notification", source="autonomy", priority=80, payload={"event_type": "hazard_detected"}))
        assert res["ok"] is True
        assert spoken_items[-1] == ("Caution, I detected a possible hazard.", "en")

        # Autonomy warnings, follow, sleep/wake, offline fallback, and proactive respect EN session/persona language
        set_active_persona("glados", meta={"id": "glados", "response_language": "en", "tts_voice_en": "glados"}, notify=False)
        brain = AutonomyBrain(
            {
                "llm": {"enabled": True},
                "offline_mode": {"enabled": True, "fallback_replies": ["Turkish config line only"]},
                "owner": {"enabled": True, "require_presence": True, "restricted_keywords": ["shutdown"]},
            }
        )
        spoken: list[dict] = []
        brain.client = MagicMock()
        brain.client.is_service_available.return_value = False
        brain.client.stop_face_follow.return_value = {"ok": True}
        brain._speak_with_mood = lambda text, emotion=None, language=None, voice=None: spoken.append(
            {"text": text, "emotion": emotion, "language": language}
        )

        # Follow stop command in English
        assert brain._handle_follow_commands("stop following me", None, "en") is True
        assert spoken[-1]["text"] == "I stopped face tracking."

        # Owner guard block warning in English
        blocked = brain._maybe_block_request("turn on laser", language="en")
        assert blocked is not None and "without my owner" in blocked[0]
        assert brain._features_locked_for_request("shutdown system", language="en") is True
        assert "is away" in spoken[-1]["text"]

        # Offline reply ignores TR-only config pool when EN is active
        assert brain._handle_offline_mode("what is happening?", "en") is True
        assert "unavailable" in spoken[-1]["text"].lower() or "unreachable" in spoken[-1]["text"].lower()

        # Companion line + prompt honor language
        gen = CompanionLineGenerator(None, {"use_llm": False, "default_language": "en"})
        assert "good morning" in (gen.generate("ritual_morning") or "").lower()
        assert "Speak ONLY in Turkish." in CompanionLineGenerator._build_prompt("proactive", {"language": "tr"})
        planner = ProactivePlanner({"cooldown_s": 0.0, "min_idle_s": 0.0, "max_per_hour": 100})
        plan = planner.propose(
            now_ts=100.0,
            idle_s=60.0,
            dominant_emotion="neutral",
            last_speaker="",
            owner_present=False,
            scene={"summary": "a cup on the desk", "importance": 0.9, "unspoken": True},
            language="en",
        )
        assert plan is not None and plan["text"].startswith("I noticed something:")
    finally:
        set_active_persona("sentry", meta={"id": "sentry", "response_language": "follow_user"}, notify=False)
