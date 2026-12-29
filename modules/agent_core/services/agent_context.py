from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

import requests

from modules.common.model_queue import MODEL_QUEUE, StreamedAnswer
from modules.common.ollama_url import normalize_ollama_url
from modules.common.remote_server import with_key

from .action_arbiter import ActionArbiter
from .agent_handlers import register_default_action_handlers
from .agent_memory_sync import AgentMemorySyncMixin
from .agent_persona import AgentPersonaMixin
from .basic_commands import BasicCommands
from .expression_arbiter import ExpressionArbiter
from .idle_behavior import IdleBehaviorSystem
from .memory import EpisodicMemory
from .progress import ProgressManager
from .safety_filter import ActionSafetyFilter
from .sensor_loop import SensorFeedbackLoop
from .slam import TopologicalMap
from .speech_arbiter import SpeechArbiter
from .tool_execution_arbiter import ToolExecutionArbiter
from .spoken_answer import SpokenAnswer
from .tool_picker import ToolPicker
from .tools import ToolRegistry
from .tri_layer import TriLayerRouter
from .vision_arbiter import VisionArbiter
from .look_first import LookFirst
from .world_state import WorldState

logger = logging.getLogger("agent.orchestrator")

try:
    import ollama
except ImportError:
    ollama = None

try:
    from modules.ai_provider.services.clients import create_llm_client
except Exception:
    create_llm_client = None


class _PriorityOllamaAdapter:
    """Wrap stock ollama.Client with the queue in front of the model while filtering ``priority``."""

    supports_priority = True

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def chat(self, *, priority: int = 0, **kwargs: Any) -> Any:
        if kwargs.get("stream"):  # the package sends the request when the first piece is read
            return StreamedAnswer(self._inner.chat(**kwargs), int(priority))
        with MODEL_QUEUE.acquire(int(priority)):
            return self._inner.chat(**kwargs)

    def list(self) -> Any:
        return self._inner.list()

    def __getattr__(self, item: str) -> Any:
        return getattr(self._inner, item)


class AgentContextMixin(AgentMemorySyncMixin, AgentPersonaMixin):
    """Initialization and context management methods for AgentOrchestrator."""

    config: Dict[str, Any]
    autonomy_client: Any
    world_state: WorldState
    memory: EpisodicMemory
    memory_consolidator: Any
    slam: TopologicalMap
    safety_filter: ActionSafetyFilter
    tool_execution_arbiter: ToolExecutionArbiter
    action_arbiter: ActionArbiter
    vision_arbiter: VisionArbiter
    expression_arbiter: ExpressionArbiter
    speech_arbiter: SpeechArbiter
    progress_manager: ProgressManager
    tool_registry: ToolRegistry
    sensor_loop: SensorFeedbackLoop
    idle_system: IdleBehaviorSystem
    router: TriLayerRouter
    subagent_profiles: Dict[str, Any]
    chat_history: List[Dict[str, Any]]
    model: str
    temperature: float
    num_ctx: int
    cooldown: float
    llm_provider: str
    clm_fallback_enabled: bool
    clm_fallback_model: str
    fallback_on_missing_model: bool
    fallback_on_error: bool
    ollama_think: Any
    chat_think: Any
    handover_wait_s: float
    tool_picker: ToolPicker
    ollama_keep_alive: Any
    request_timeout: float
    status_interval_s: float
    max_steps: int
    ollama_base_url: str
    ollama_client: Any
    provider_client: Any
    provider_name: str
    _cached_model_names: List[str]
    _cached_model_names_ts: float
    _gateway_base_url: str
    _action_http_timeout_s: float
    _look_around_dwell_s: float
    tri_layer_enabled: bool
    api_native_tools: bool
    fast_path_enabled: bool
    fast_path_max_chars: int
    fast_path_num_predict: int
    fast_path_max_steps: int
    subagent_max_steps: int
    subagent_workers: int
    persona_system_prompt: str
    persona_num_predict: int
    persona_stream_enabled: bool
    chat_num_predict: int

    def _init_gateway_config(self, config: Dict[str, Any]) -> None:
        actions_cfg = config.get("actions", {}) if isinstance(config.get("actions", {}), dict) else {}
        try:
            from modules.gateway.url import resolve_config_url, resolve_gateway_base_url
            default_gw = resolve_gateway_base_url(self.config)
            raw_gw = str(actions_cfg.get("gateway_base_url", default_gw)).strip()
            self._gateway_base_url = resolve_config_url(raw_gw, default_gw).rstrip("/")
        except Exception:
            self._gateway_base_url = str(actions_cfg.get("gateway_base_url", "http://127.0.0.1:8080")).rstrip("/")
        self._action_http_timeout_s = float(actions_cfg.get("http_timeout_s", 2.5))
        self._look_around_dwell_s = max(0.0, float(actions_cfg.get("look_around_dwell_s", 0.6)))

    def _init_llm_settings(self, config: Dict[str, Any]) -> Dict[str, Any]:
        from modules.common.model_roles import DEFAULT_CHAT_MODEL, resolve_role_model

        agent_cfg = config.get("agent", {})
        self.model = resolve_role_model(
            config,
            "chat",
            fallback=agent_cfg.get("model") or DEFAULT_CHAT_MODEL,
        )
        self.temperature = agent_cfg.get("temperature", 0.15)
        self.num_ctx = agent_cfg.get("num_ctx", 8192)
        self.cooldown = agent_cfg.get("cooldown_s", 1.0)
        llm_cfg = config.get("llm", {}) if isinstance(config.get("llm", {}), dict) else {}
        self.llm_provider = str(llm_cfg.get("provider", "ollama")).strip().lower() or "ollama"
        self.clm_fallback_enabled = bool(llm_cfg.get("clm_fallback_enabled", True))
        self.clm_fallback_model = str(llm_cfg.get("clm_fallback_model", agent_cfg.get("clm_fallback_model", ""))).strip()
        self.fallback_on_missing_model = bool(llm_cfg.get("fallback_on_missing_model", True))
        self.fallback_on_error = bool(llm_cfg.get("fallback_on_error", True))
        self.ollama_think = llm_cfg.get("think", True)
        self.chat_think = llm_cfg.get("chat_think", self.ollama_think)
        self.handover_wait_s = self._safe_float(agent_cfg.get("handover_wait_s", 5.0), fallback=5.0, minimum=0.1)
        self.gone_s = self._safe_float(agent_cfg.get("gone_s", 60.0), fallback=60.0, minimum=0.0)
        self.tool_picker = ToolPicker(agent_cfg.get("tool_picker"))
        self.spoken_answer = SpokenAnswer(agent_cfg.get("spoken_answer"))
        self.ollama_keep_alive = llm_cfg.get("keep_alive", -1)
        MODEL_QUEUE.own_wait_s = self._safe_float(llm_cfg.get("own_wait_s", 10.0), fallback=10.0, minimum=0.0)
        self.request_timeout = self._safe_float(
            agent_cfg.get("request_timeout", agent_cfg.get("ollama_request_timeout", 60.0)), fallback=60.0, minimum=1.0,
        )
        MODEL_QUEUE.own_silence_s = self.request_timeout
        self.stream_quiet_s = self._safe_float(agent_cfg.get("stream_quiet_s", 1.5), fallback=1.5, minimum=0.0)
        self.stream_checks = self._safe_int(agent_cfg.get("stream_checks", 2), fallback=2, minimum=1)
        self.status_interval_s = self._safe_float(agent_cfg.get("status_interval_s", 2.0), fallback=2.0, minimum=0.2)
        self.max_steps = self._safe_int(
            agent_cfg.get("max_steps", agent_cfg.get("max_tool_loops", 10)), fallback=10, minimum=1,
        )
        self.ollama_base_url = self._resolve_ollama_base_url(agent_cfg)
        if self.llm_provider != "ollama":
            logger.info("Agent Core running in provider mode: %s (limited tool-calling adaptation enabled)", self.llm_provider)
        return agent_cfg

    def _init_llm_clients(self) -> None:
        self.ollama_client = None
        self.provider_client = None
        self.provider_name = self.llm_provider
        self._cached_model_names = []
        self._cached_model_names_ts = 0.0
        self._ollama_unavailable_until = 0.0
        self._ollama_unavailable_reason = ""
        self._ollama_probe_ok_until = 0.0
        if ollama:
            try:
                self.ollama_base_url = normalize_ollama_url(getattr(self, "ollama_base_url", None))
                raw_client = ollama.Client(host=self.ollama_base_url, timeout=self.request_timeout, **with_key(self.ollama_base_url))
                self.ollama_client = _PriorityOllamaAdapter(raw_client)
            except Exception as exc:
                logger.warning("Ollama client init failed for host %s: %s", self.ollama_base_url, exc)
                try:
                    raw_client = ollama.Client(host=self.ollama_base_url, **with_key(self.ollama_base_url))
                    self.ollama_client = _PriorityOllamaAdapter(raw_client)
                except Exception:
                    self.ollama_client = None
        if self.llm_provider != "ollama" and create_llm_client:
            try:
                self.provider_client, self.provider_name = create_llm_client(self.config)
                logger.info("LLM provider client ready: %s (model=%s)", self.provider_name, getattr(self.provider_client, "model", ""))
            except Exception as exc:
                logger.error("Provider client init failed for %s: %s", self.llm_provider, exc)
        if hasattr(self, "_init_translator"):
            self._init_translator(self.config)

    def _init_subsystems(self, config: Dict[str, Any]) -> None:
        sensor_cfg = self.config.get("sensor_loop") or {}
        self.world_state = WorldState()
        self.world_state.scene_max_age_s = self._safe_float(
            sensor_cfg.get("scene_max_age_s", 45.0), fallback=45.0, minimum=1.0
        )
        agent_cfg = self.config.get("agent") or {}
        self.look_first = LookFirst(agent_cfg.get("look_first"))
        self.memory = EpisodicMemory()
        self.memory_consolidator = self._build_memory_consolidator()
        self.slam = TopologicalMap()
        self.safety_filter = ActionSafetyFilter(config)
        if hasattr(self.safety_filter, "set_world_state"):
            self.safety_filter.set_world_state(self.world_state)
        self.tool_execution_arbiter = ToolExecutionArbiter()
        self.action_arbiter = ActionArbiter(safety_filter=self.safety_filter, **config.get("action_arbiter", {}))
        self.vision_arbiter = VisionArbiter()
        expression_lease_cfg = config.get("expression_lease", {}) if isinstance(config.get("expression_lease"), dict) else {}
        from modules.common.led_write_policy import get_shared_policy

        self.expression_arbiter = get_shared_policy(expression_lease_cfg)
        self.speech_arbiter = SpeechArbiter(**config.get("speech_arbiter", {}))
        progress_cfg = config.get("progress", {}) if isinstance(config.get("progress", {}), dict) else {}
        self.progress_manager = ProgressManager(
            speech_arbiter=self.speech_arbiter,
            persona_start_min_elapsed_s=self._safe_float(
                progress_cfg.get("persona_start_min_elapsed_s", 4.0), fallback=4.0, minimum=0.0,
            ),
            interaction_emit_fn=(
                self.autonomy_client.push_interaction_event
                if self.autonomy_client and hasattr(self.autonomy_client, "push_interaction_event")
                else None
            ),
        )
        self.progress_manager.attach_arbiters(
            action_arbiter=self.action_arbiter, vision_arbiter=self.vision_arbiter,
            expression_arbiter=self.expression_arbiter, tool_execution_arbiter=self.tool_execution_arbiter,
        )
        self.tool_registry = ToolRegistry(
            client=self.autonomy_client,
            memory=self.memory,
            slam=self.slam,
            world_state=self.world_state,
            safety_filter=self.safety_filter,
            tool_execution_arbiter=self.tool_execution_arbiter,
            vision_arbiter=self.vision_arbiter,
            vlm_ask_timeout_s=float((config.get("tool_execution", {}) or {}).get("timeout_s", 22.0)),
            gateway_base_url=self._gateway_base_url,
            action_arbiter=self.action_arbiter,
            expression_arbiter=self.expression_arbiter,
            mcp_client=getattr(self, "mcp_client", None),
            localize_speech_fn=getattr(self, "_localize_tool_speech", None),
            settings=config.get("agent"),
        )
        if self.memory_consolidator is not None:
            self.tool_registry.also_forgets.append(self.memory_consolidator)
        self.tool_registry.said_in_this_talk = self.told_in_this_talk
        self.basic_commands = BasicCommands(self.tool_registry)
        runtime_cfg = config.get("agent_runtime", {}) if isinstance(config.get("agent_runtime"), dict) else {}
        from .runtime import CapabilityIndex, DecisionTraceStore, FailureClassifier, GoalStore, ProgressTracker, RecoveryManager
        from .runtime.native_tool_recovery import NativeToolRecovery

        self.decision_traces = DecisionTraceStore(
            maxlen=int(runtime_cfg.get("decision_trace_maxlen", 64)),
            log_path=runtime_cfg.get("decision_trace_log_path") or None,
            max_bytes=int(runtime_cfg.get("decision_trace_log_max_bytes", 262144)),
            backup_count=int(runtime_cfg.get("decision_trace_log_backups", 2)),
        )
        gp_cfg = runtime_cfg.get("goal_persistence") if isinstance(runtime_cfg.get("goal_persistence"), dict) else {}
        self.goal_store = GoalStore(
            enabled=bool(gp_cfg.get("enabled", True)),
            backend=str(gp_cfg.get("backend", "memory")),
            ttl_s=float(gp_cfg.get("ttl_s", 600.0)),
            db_path=gp_cfg.get("db_path") or None,
        )
        self.capability_index = CapabilityIndex.from_robot_registry()
        self.failure_classifier = FailureClassifier()
        self.recovery_manager = RecoveryManager()
        self.native_progress = ProgressTracker(
            max_identical=int(runtime_cfg.get("max_identical_actions", 3)),
            max_zero_progress=int(runtime_cfg.get("max_zero_progress", 3)),
        )
        self._native_tool_recovery_factory = lambda goal_id="native_turn": NativeToolRecovery(
            classifier=self.failure_classifier,
            recovery=self.recovery_manager,
            capabilities=self.capability_index,
            progress=ProgressTracker(
                max_identical=int(runtime_cfg.get("max_identical_actions", 3)),
                max_zero_progress=int(runtime_cfg.get("max_zero_progress", 3)),
            ),
            traces=self.decision_traces,
            max_retries=int(
                (config.get("tool_execution", {}) or {}).get(
                    "max_retries", runtime_cfg.get("max_retries", 1)
                )
            ),
            goal_id=goal_id,
        )

    def _init_background_threads(self) -> None:
        sensor_cfg = self.config.get("sensor_loop", {}) if isinstance(self.config.get("sensor_loop", {}), dict) else {}
        self.sensor_loop = SensorFeedbackLoop(
            self.world_state,
            client=self.autonomy_client,
            enabled=bool(sensor_cfg.get("enabled", True)),
            poll_hz=self._safe_float(sensor_cfg.get("poll_hz", 2.0), fallback=2.0, minimum=0.1),
            hardware_interval_s=self._safe_float(sensor_cfg.get("hardware_interval_s", 2.0), fallback=2.0, minimum=0.2),
            visual_context_interval_s=self._safe_float(sensor_cfg.get("visual_context_interval_s", 10.0), fallback=10.0, minimum=1.0),
            battery_interval_s=self._safe_float(sensor_cfg.get("battery_interval_s", 30.0), fallback=30.0, minimum=1.0),
            skip_hardware_on_pc=bool(sensor_cfg.get("skip_hardware_on_pc", True)),
        )
        idle_cfg = self.config.get("idle") if isinstance(self.config.get("idle"), dict) else {}
        self.idle_system = IdleBehaviorSystem(
            self,
            client=self.autonomy_client,
            enabled=bool(idle_cfg.get("enabled", False)),
            breathe_interval_s=self._safe_float(idle_cfg.get("breathe_interval_s", 15.0), fallback=15.0, minimum=1.0),
        )
        if self.autonomy_client and hasattr(self.autonomy_client, "set_stt_suppressed"):
            self.speech_arbiter.set_tts_state_callback(lambda active: self.autonomy_client.set_stt_suppressed(bool(active)))
        if self.autonomy_client and hasattr(self.autonomy_client, "stop_speaking"):
            self.speech_arbiter.set_stop_playback_fn(self.autonomy_client.stop_speaking)
        def _fallback_speak_lang(explicit: Optional[str] = None) -> str:
            raw_exp = str(explicit or "").strip()
            if raw_exp:
                return raw_exp
            resolver = getattr(self, "_resolve_active_response_language", None)
            if callable(resolver):
                return resolver("tr")
            return str(getattr(self, "_active_response_language", "") or "tr").strip().lower() or "tr"

        def _with_voice(say: Any) -> Any:
            def _say(text: str, tone: Any = None, language: Any = None, trace_id: Any = None, voice: Any = None) -> Any:
                lang = _fallback_speak_lang(language)
                return say(
                    text, tone=tone, language=lang, trace_id=trace_id, voice=voice or self.effective_tts_voice(lang)
                )

            return _say

        if self.autonomy_client and hasattr(self.autonomy_client, "speak_preferred"):
            self.speech_arbiter.set_speak_fn(_with_voice(self.autonomy_client.speak_preferred))
            if hasattr(self.autonomy_client, "prepare_speech"):
                self.speech_arbiter.set_prepare_fn(_with_voice(self.autonomy_client.prepare_speech))
        else:
            self.speech_arbiter.set_speak_fn(
                lambda text, tone=None, language=None, trace_id=None, voice=None: self._handle_speak_fallback(
                    text,
                    tone=tone,
                    language=_fallback_speak_lang(language),
                    trace_id=trace_id,
                )
            )
        self._register_action_handlers()

    def _init_tri_layer(self, config: Dict[str, Any], agent_cfg: Dict[str, Any]) -> None:
        tri_cfg = config.get("tri_layer", {}) if isinstance(config.get("tri_layer", {}), dict) else {}
        router_cfg = tri_cfg.get("router", {}) if isinstance(tri_cfg.get("router", {}), dict) else {}
        subagent_cfg = tri_cfg.get("subagent", {}) if isinstance(tri_cfg.get("subagent", {}), dict) else {}
        persona_cfg = tri_cfg.get("persona", {}) if isinstance(tri_cfg.get("persona", {}), dict) else {}
        default_modules = router_cfg.get("default_modules", ["autonomy", "agent_core"])
        if not isinstance(default_modules, list):
            default_modules = ["autonomy", "agent_core"]
        if not self._vision_input_available():
            default_modules = [m for m in default_modules if str(m).strip().lower() != "vlm_bridge"]
        profiles_override = tri_cfg.get("profiles") if isinstance(tri_cfg.get("profiles"), dict) else None
        from .tri_layer import build_subagent_profiles
        self.subagent_profiles = build_subagent_profiles(profiles_override)
        from .system1_engine import System1Engine

        self.system1_engine = System1Engine.get_instance(config)
        self.sensor_loop.system1_engine = self.system1_engine
        self.router = TriLayerRouter(
            profiles=self.subagent_profiles,
            max_subagents=self._safe_int(router_cfg.get("max_subagents", 2), fallback=2, minimum=1),
            default_modules=default_modules,
            system1_engine=self.system1_engine,
        )
        self.tri_layer_enabled = bool(tri_cfg.get("enabled", True))
        self.api_native_tools = bool(tri_cfg.get("api_native_tools", False))
        fast_cfg = tri_cfg.get("fast_path", {}) if isinstance(tri_cfg.get("fast_path"), dict) else {}
        self.fast_path_enabled = bool(fast_cfg.get("enabled", True))
        self.fast_path_max_chars = self._safe_int(fast_cfg.get("max_chars", 32), fallback=32, minimum=1)
        self.fast_path_num_predict = self._safe_int(fast_cfg.get("num_predict", 80), fallback=80, minimum=10)
        self.fast_path_max_steps = self._safe_int(fast_cfg.get("max_steps", 2), fallback=2, minimum=1)
        self.subagent_max_steps = self._safe_int(subagent_cfg.get("max_steps", 4), fallback=4, minimum=1)
        self.subagent_workers = self._safe_int(subagent_cfg.get("max_parallel_workers", 3), fallback=3, minimum=1)
        self.persona_system_prompt = str(persona_cfg.get("system_prompt") or "").strip()
        self.persona_num_predict = self._safe_int(persona_cfg.get("num_predict", 160), fallback=160, minimum=10)
        self.persona_stream_enabled = bool(persona_cfg.get("stream_enabled", persona_cfg.get("stream", False)))
        self.chat_num_predict = self._safe_int(
            agent_cfg.get("chat_num_predict", agent_cfg.get("num_predict", 2048)),
            fallback=2048,
            minimum=10,
        )
        if hasattr(self, "_init_persona_runtime"):
            self._init_persona_runtime(config, configured_prompt=self.persona_system_prompt)
            reg = getattr(self, "tool_registry", None)
            if reg is not None:
                reg.persona_manager = getattr(self, "persona_manager", None)
                reg.apply_persona_fn = lambda name, lang="": self.apply_persona(name, response_language=lang)

    def _vision_input_available(self) -> bool:
        if self.autonomy_client and hasattr(self.autonomy_client, "is_vision_input_available"):
            try:
                return bool(self.autonomy_client.is_vision_input_available())
            except Exception:
                return False
        return True

    def _register_action_handlers(self) -> None:
        register_default_action_handlers(self)

    def _resolve_ollama_base_url(self, agent_cfg: Dict[str, Any]) -> str:
        try:
            from modules.ai_provider.services.clients import resolve_ollama_base_url
            return resolve_ollama_base_url(self.config, agent_cfg.get("ollama_base_url", "http:"))
        except Exception:
            return str(agent_cfg.get("ollama_base_url", "http:"))

    @staticmethod
    def _safe_float(value: Any, fallback: float = 0.0, minimum: Optional[float] = None) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            parsed = float(fallback)
        if minimum is not None:
            parsed = max(float(minimum), parsed)
        return parsed

    @staticmethod
    def _safe_int(value: Any, fallback: int = 0, minimum: Optional[int] = None) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = int(fallback)
        if minimum is not None:
            parsed = max(int(minimum), parsed)
        return parsed

    def check_survival_drives(self) -> Optional[str]:
        """How the robot feels with an almost empty battery or a hot computer; it still does what it is asked."""
        world_state = getattr(self, "world_state", None)
        state = world_state.get_state() if hasattr(world_state, "get_state") else {}
        battery, celsius = state.get("battery_percent"), state.get("cpu_temp_c")
        if battery is not None and float(battery) < 15.0:
            return (
                f"[LOW BATTERY] {battery} percent left, so you feel tired. Answer and do what you are asked as always. "
                "Mention the battery only when they ask how you are or want you to drive. You cannot charge yourself."
            )
        if celsius is not None and float(celsius) > 80.0:
            return f"[HOT] Your computer is at {celsius} °C, so you feel hot. Keep the answer short."
        return None

    @staticmethod
    def _is_real_ollama_client(client: Any) -> bool:
        if client is None or ollama is None:
            return False
        ollama_cls = getattr(ollama, "Client", None)
        if not isinstance(ollama_cls, type):
            return False
        inner = getattr(client, "_inner", client)
        return isinstance(inner, ollama_cls)

    @staticmethod
    def _is_provider_transport_error(exc: BaseException) -> bool:
        if isinstance(exc, (ConnectionError, TimeoutError, OSError, requests.exceptions.RequestException)):
            return True
        if type(exc).__name__ in {
            "CircuitOpenError",
            "ConnectError",
            "ConnectTimeout",
            "ReadTimeout",
            "WriteTimeout",
            "PoolTimeout",
            "NetworkError",
            "RemoteProtocolError",
        }:
            return True
        try:
            import httpx

            if isinstance(exc, httpx.TransportError):
                return True
        except Exception:
            pass
        try:
            import httpcore

            if isinstance(exc, (httpcore.NetworkError, httpcore.TimeoutException)):
                return True
        except Exception:
            pass
        return False

    def _mark_ollama_unavailable(self, reason: Any, ttl_s: float = 5.0) -> None:
        self._ollama_probe_ok_until = 0.0
        self._ollama_unavailable_until = time.monotonic() + max(0.5, float(ttl_s))
        self._ollama_unavailable_reason = str(reason or "ollama_unavailable")

    def _probe_ollama_connectivity(self) -> Optional[str]:
        now = time.monotonic()
        unavail_until = float(getattr(self, "_ollama_unavailable_until", 0.0) or 0.0)
        if unavail_until > now:
            return str(getattr(self, "_ollama_unavailable_reason", "") or "ollama_unavailable")

        client = getattr(self, "ollama_client", None)
        if client is None:
            return "ollama_client_missing"
        if not self._is_real_ollama_client(client):
            return None

        ok_until = float(getattr(self, "_ollama_probe_ok_until", 0.0) or 0.0)
        if ok_until > now:
            return None

        base_url = str(getattr(self, "ollama_base_url", "") or "").strip().rstrip("/")
        if not base_url:
            return "ollama_base_url_missing"

        try:
            resp = requests.get(f"{base_url}/api/tags", timeout=2.0, **with_key(base_url))
            status = int(getattr(resp, "status_code", 0) or 0)
            if status >= 500 or status == 0:
                reason = f"http_{status}"
                self._mark_ollama_unavailable(reason)
                return reason
            self._ollama_probe_ok_until = time.monotonic() + 60.0
            self._ollama_unavailable_until = 0.0
            self._ollama_unavailable_reason = ""
            return None
        except Exception as exc:
            self._mark_ollama_unavailable(exc)
            return str(exc)

    def _model_was_just_gone(self) -> bool:
        """Asking a computer that is off takes two seconds; for a while the simple commands do without that."""
        since = float(getattr(self, "_ollama_unavailable_until", 0.0) or 0.0)
        return bool(getattr(self, "_ollama_unavailable_reason", "")) and time.monotonic() < since + getattr(self, "gone_s", 60.0)

    def _ollama_answers(self) -> bool:
        """Is the model's computer still there? Asked when an answer stops in the middle.

        The version costs Ollama nothing. For the list of models it reads files, which took over a second while it
        was writing an answer.
        """
        if not self._is_real_ollama_client(getattr(self, "ollama_client", None)):
            return True
        try:
            url = f"{str(self.ollama_base_url).rstrip('/')}/api/version"
            return requests.get(url, timeout=1.0, **with_key(url)).status_code < 500
        except Exception:
            return False

    def _provider_unavailable_payload(
        self,
        *,
        session_language: Optional[str] = None,
        event_type: Optional[str] = None,
        reason: str = "",
        trace_id: Optional[str] = None,
        half_said: bool = False,
    ) -> Dict[str, Any]:
        if session_language is None:
            resolver = getattr(self, "_resolve_active_response_language", None)
            lang = resolver("tr") if callable(resolver) else (str(getattr(self, "_active_response_language", "") or "tr").strip().lower() or "tr")
        else:
            raw_lang = str(session_language or "tr").strip().lower()
            eff_fn = getattr(self, "_effective_response_language", None)
            lang = eff_fn(raw_lang) if callable(eff_fn) else raw_lang
        if event_type:
            text = ""
        else:
            from .progress import get_progress_message

            default_txt = (
                "I can't reach my computer right now."
                if lang.startswith("en")
                else "Şu an bilgisayarıma ulaşamıyorum."
            )
            text = get_progress_message(lang, "provider_lost" if half_said else "provider_unavailable", default_txt)
        payload: Dict[str, Any] = {
            "ok": False,
            "error": "ollama_unavailable",
            "text": text,
            "thoughts": f"LLM unavailable: {reason}" if reason else "LLM unavailable.",
            "actions": [],
            "plan": [],
        }
        if reason:
            payload["detail"] = reason
        if trace_id is not None:
            payload["trace_id"] = trace_id
        return payload

    def _check_provider_availability(self) -> Optional[Dict[str, Any]]:
        resolver = getattr(self, "_resolve_active_response_language", None)
        active_lang = (
            resolver("tr")
            if callable(resolver)
            else (str(getattr(self, "_active_response_language", "") or "tr").strip().lower() or "tr")
        )
        if self.llm_provider != "ollama":
            if self.provider_client is None:
                text = (
                    f"{self.llm_provider} sağlayıcısı şu anda kullanılamıyor."
                    if active_lang.startswith("tr")
                    else f"Provider {self.llm_provider} is not available"
                )
                return {
                    "ok": False,
                    "error": "provider_unavailable",
                    "text": text,
                    "thoughts": f"Provider {self.llm_provider} is not available.",
                    "actions": [],
                    "plan": [],
                }
            return None
        reason = self._probe_ollama_connectivity()
        if reason:
            return self._provider_unavailable_payload(session_language=active_lang, reason=reason)
        return None
