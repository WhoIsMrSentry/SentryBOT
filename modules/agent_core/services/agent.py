from __future__ import annotations

from contextlib import contextmanager
import logging
import threading
import time
import uuid
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

from .agent_context import AgentContextMixin
from .agent_history import AgentHistoryMixin
from .agent_translation import split_companion_suffix
from .agent_turn import AgentTurnMixin
from .forgetting import forgot_something
from .model_warm_up import ModelWarmUp
from modules.common.latency_trace import latency_trace
from modules.common.model_policy import get_model_policy  # type: ignore
from modules.common.model_queue import MODEL_QUEUE, ask_for_itself
from modules.common.model_roles import (
    ROLE_CHAT,
    explicit_single_model_mode,
    infer_prompt_role,
    resolve_role_model,
)
from modules.common.persona_scope import get_active_persona
from .system1_action_contract import bind_system1_action_proposal
from .waiting_word import WaitingWord

logger = logging.getLogger("agent.orchestrator")


class AgentOrchestrator(AgentContextMixin, AgentTurnMixin, AgentHistoryMixin):
    """LLM turn orchestrator invoked by autonomy. Does not own the life loop.

    Autonomy decides whether to act; this class runs one tool-calling turn.
    """

    _make_way: Optional[Callable[[], None]] = None
    warm_up: Optional[ModelWarmUp] = None

    def __init__(self, config: dict, autonomy_client=None):
        self.config = config
        self.autonomy_client = autonomy_client
        if hasattr(self, "_warn_insecure_defaults"):
            self._warn_insecure_defaults(config)

        self._init_gateway_config(config)
        agent_cfg = self._init_llm_settings(config)
        self._init_llm_clients()
        self._init_subsystems(config)
        self._init_background_threads()
        self._init_chat_history(agent_cfg)
        self._init_tri_layer(config, agent_cfg)
        self.warm_up = ModelWarmUp(agent_cfg.get("warm_up"), self.ollama_base_url, self._loading_request, self._read_prompt_ahead)

        self.last_run = 0.0
        self.is_busy = False
        self._active_progress_token: str = ""
        self.last_routed_subagents: List[str] = []
        self._turn_lock = threading.Lock()
        self._turn_epoch_lock = threading.RLock()
        self._active_turn_token: str = ""
        self._active_turn_cancel: Optional[threading.Event] = None
        self._active_turn_thread_id: Optional[int] = None
        self._external_persona_epoch: int = 0
        self._just_cancelled_until: float = 0.0
        self._unwanted_turn: str = ""
        self._ack_tls = threading.local()
        if getattr(self, "_history_lock", None) is None:
            self._history_lock = threading.RLock()

    @contextmanager
    def suppress_ack(self) -> Iterator[None]:
        """Suppress immediate spoken ack fillers for autonomous background turns."""
        tls = getattr(self, "_ack_tls", None)
        if tls is None:
            tls = threading.local()
            self._ack_tls = tls
        prev = int(getattr(tls, "depth", 0) or 0)
        tls.depth = prev + 1
        try:
            yield
        finally:
            tls.depth = prev

    def _is_ack_suppressed(self) -> bool:
        tls = getattr(self, "_ack_tls", None)
        return bool(tls is not None and int(getattr(tls, "depth", 0) or 0) > 0)

    def start(self) -> None:
        """Start background subsystems."""
        self._stopped_once = False
        self.sensor_loop.start()
        self.idle_system.start()
        self.speech_arbiter.start()
        self._warm_up_in_background()
        logger.info("AgentOrchestrator subsystems started.")

    def _warm_up_in_background(self) -> None:
        """The first question finds the fast decision and the language model ready."""
        import os

        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        if getattr(self, "_warmup_started", False):
            return
        self._warmup_started = True
        if self.warm_up is not None and self.llm_provider == "ollama" and self._is_real_ollama_client(self.ollama_client):
            self.warm_up.start()

        def _warm_system1() -> None:
            try:
                from .system1_engine import System1Engine

                engine = System1Engine.get_instance()
                if engine is not None and getattr(engine, "enabled", True):
                    engine.decide("merhaba")
            except Exception as exc:
                logger.debug("System 1 warmup skipped: %s", exc)

        threading.Thread(target=_warm_system1, name="agent-runtime-warmup", daemon=True).start()

    def _loading_request(self) -> Dict[str, Any]:
        """Without words Ollama only loads the model. Another context size would make it load once more."""
        model = self._pick_runtime_model(self._get_active_persona_model())
        return {"model": model, "messages": [], "keep_alive": self.ollama_keep_alive, "options": {"num_ctx": self.num_ctx}}

    def _read_prompt_ahead(self) -> None:
        """Let Ollama read the unchanging start of every request, unless somebody waits for an answer already."""
        self._ollama_probe_ok_until = time.monotonic() + 60.0
        if self.is_busy:
            return
        self._chat_turn(
            self._get_active_persona_model(),
            [{"role": "system", "content": self._stable_system_prompt("tr")}, {"role": "user", "content": "..."}],
            self.tool_picker.pick("", self.tool_registry.get_tool_schema()),
            {"num_predict": 1, "num_ctx": self.num_ctx, "temperature": self.temperature},
        )

    def stop(self) -> None:
        if getattr(self, "_stopped_once", False):
            return
        self._stopped_once = True
        if self.warm_up is not None:
            self.warm_up.stop()
        self.sensor_loop.stop()
        self.idle_system.stop()
        self.speech_arbiter.stop()
        if hasattr(self, "_shutdown_memory_consolidator"):
            self._shutdown_memory_consolidator()
        self._close_history()
        registry = getattr(self, "tool_registry", None)
        if registry is not None and hasattr(registry, "close"):
            try:
                registry.close()
            except Exception:
                pass
        handler_sess = getattr(self, "_handler_http_session", None)
        if handler_sess is not None and hasattr(handler_sess, "close"):
            try:
                handler_sess.close()
            except Exception:
                pass
        goal_store = getattr(self, "goal_store", None)
        if goal_store is not None and hasattr(goal_store, "close"):
            try:
                goal_store.close()
            except Exception:
                pass
        if hasattr(self, "_close_persona_runtime"):
            self._close_persona_runtime()
        logger.info("AgentOrchestrator subsystems stopped.")


    def _ensure_turn_state_lock(self) -> threading.RLock:
        lock = getattr(self, "_turn_epoch_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._turn_epoch_lock = lock
        return lock

    def drop_answer(self, reason: str = "") -> bool:
        """Somebody cut the robot short: be silent, and do not come back to that question with the next one."""
        with self._ensure_turn_state_lock():
            self._unwanted_turn = getattr(self, "_active_turn_token", "") or getattr(self, "_unwanted_turn", "")
            return self.cancel_active_turn(reason=reason, interrupt_speech=True)

    def cancel_active_turn(self, reason: str = "", *, interrupt_speech: bool = True) -> bool:
        """Signal the currently running turn to abort streaming, tool calls, and history writes."""
        with self._ensure_turn_state_lock():
            cancel_ev = getattr(self, "_active_turn_cancel", None)
            had_turn = bool(getattr(self, "_active_turn_token", "") or getattr(self, "is_busy", False))
            if cancel_ev is not None:
                cancel_ev.set()
            self._active_turn_token = ""
            if had_turn:
                self._just_cancelled_until = time.monotonic() + 2.0
        if had_turn:
            logger.debug("Cancelled active agent turn (reason=%s)", reason or "unspecified")
        registry = getattr(self, "tool_registry", None)
        if had_turn and hasattr(registry, "stop_searching"):
            registry.stop_searching()
        if interrupt_speech:
            arbiter = getattr(self, "speech_arbiter", None)
            if arbiter is not None and hasattr(arbiter, "interrupt_all"):
                try:
                    arbiter.interrupt_all()
                except Exception:
                    pass
        return had_turn

    def _is_turn_cancelled(
        self,
        turn_token: str,
        cancel_event: Optional[threading.Event],
        start_persona_epoch: int,
    ) -> bool:
        if cancel_event is not None and cancel_event.is_set():
            return True
        if getattr(self, "_stopped_once", False):
            return True
        if getattr(self, "_active_turn_token", turn_token) != turn_token:
            return True
        if int(getattr(self, "_external_persona_epoch", 0) or 0) != start_persona_epoch:
            return True
        return False

    def _try_enter_turn(self, prompt: str, *, bypass_cooldown: bool = False) -> bool:
        """Enter one agent turn if no other turn is active."""
        if getattr(self, "_turn_lock", None) is None:
            self._turn_lock = threading.Lock()
        if not hasattr(self, "is_busy"):
            self.is_busy = False
        if not hasattr(self, "last_run"):
            self.last_run = 0.0
        if not hasattr(self, "cooldown"):
            self.cooldown = 0.0
        if not prompt:
            return False
        just_cancelled = time.monotonic() < float(getattr(self, "_just_cancelled_until", 0.0) or 0.0)
        if just_cancelled:  # the old turn is on its way out
            acquired = self._turn_lock.acquire(timeout=float(getattr(self, "handover_wait_s", 5.0)))
        elif bypass_cooldown:
            acquired = self._turn_lock.acquire(timeout=1.5)
        else:
            acquired = self._turn_lock.acquire(blocking=False)
        if not acquired:
            return False
        now = time.time()
        if self.is_busy or (not bypass_cooldown and not just_cancelled and now - self.last_run < self.cooldown):
            self._turn_lock.release()
            return False
        if not bypass_cooldown:
            self.last_run = now
        self.is_busy = True
        return True

    def _exit_turn(self) -> None:
        """Leave the active agent turn and release the turn lock."""
        if getattr(self, "_turn_lock", None) is None:
            self._turn_lock = threading.Lock()
        self.is_busy = False
        try:
            self._turn_lock.release()
        except RuntimeError:
            logger.debug("agent turn lock release requested while unlocked", exc_info=True)

    def _current_speech_tone(self) -> Optional[Dict[str, Any]]:
        """Take one safe mood snapshot for every spoken chunk in this turn."""
        mood_manager = getattr(self, "mood_manager", None)
        get_tone = getattr(mood_manager, "get_speech_tone", None)
        if not callable(get_tone):
            return None
        try:
            tone = get_tone()
            return dict(tone) if isinstance(tone, dict) and tone else None
        except Exception:
            logger.debug("Could not resolve mood-aware speech tone", exc_info=True)
            return None

    def _record_system1_latency(self, trace_id: str) -> None:
        """Keep System 1 time separate from model TTFT in the turn trace."""
        decision = getattr(self, "_last_system1_fast_path_decision", None)
        if decision is None:
            return
        try:
            latency_trace.mark(
                trace_id,
                "system1.inference",
                {
                    "inference_ms": max(0.0, float(getattr(decision, "inference_ms", 0.0) or 0.0)),
                    "target_module": str(getattr(decision, "target_module", "") or ""),
                    "urgency": float(getattr(decision, "urgency_score", 0.0) or 0.0),
                },
            )
        except Exception:
            logger.debug("Could not record System 1 inference latency", exc_info=True)

    @staticmethod
    def _bind_system1_action_request(decision: Any, request_id: str) -> None:
        """Attach the current internal request ID to an inert System 1 proposal."""
        proposal = getattr(decision, "suggested_action", None)
        if proposal is None:
            return
        decision.suggested_action = bind_system1_action_proposal(proposal, request_id)

    def route_preview(self, user_prompt: str) -> Dict[str, Any]:
        modules = self.router.route(user_prompt)
        return {
            "enabled": self.tri_layer_enabled,
            "modules": modules,
            "available": sorted(self.subagent_profiles.keys()),
        }

    def generate_reflection(self, prompt: str) -> Optional[str]:
        """Generate an episodic dream reflection using the configured LLM client."""
        try:
            if getattr(self, "provider_client", None) is not None and hasattr(self.provider_client, "generate_text"):
                return self.provider_client.generate_text(prompt)
            if getattr(self, "ollama_client", None) is not None:
                reflection_model = resolve_role_model(
                    getattr(self, "config", None),
                    "reflection",
                    fallback=self.model,
                )
                resp = ask_for_itself(
                    self.ollama_client,
                    model=reflection_model,
                    messages=[{"role": "user", "content": prompt}],
                    options={"temperature": 0.4, "num_ctx": int(getattr(self, "num_ctx", 8192) or 8192)},
                )
                if isinstance(resp, dict):
                    msg = resp.get("message") or {}
                    return str(msg.get("content", "")).strip() or None
                if hasattr(resp, "message") and hasattr(resp.message, "content"):
                    return str(resp.message.content).strip() or None
        except Exception as exc:
            logger.debug("generate_reflection failed: %s", exc)
        return None

    def _get_active_persona_model(self, prompt: str = "") -> str:
        """Resolve the model for the native tool loop using role-aware model policy and active persona."""
        cfg = getattr(self, "config", None)
        policy = get_model_policy()
        resolved = policy.resolve_model(cfg)
        default_model = str(resolved.get("model", self.model))
        if explicit_single_model_mode(cfg) is True:
            return default_model
        role = infer_prompt_role(prompt) if prompt else ROLE_CHAT
        if role != ROLE_CHAT:
            selected = resolve_role_model(cfg, role, prompt=prompt, fallback=default_model)
        else:
            selected = resolve_role_model(cfg, ROLE_CHAT, fallback=default_model)
        resolver = getattr(self, "_resolve_non_sentry_model", None)
        return resolver(selected) if callable(resolver) else selected

    def _resolve_turn_system1_decision(self, user_prompt: str, s1_eng: Any) -> Any:
        """Reuse an existing System 1 decision for the current prompt when available."""
        s1_dec = getattr(self, "_last_system1_fast_path_decision", None)
        if s1_dec is not None:
            return s1_dec
        precomputed = getattr(self, "_precomputed_system1_decision", None)
        if isinstance(precomputed, tuple) and len(precomputed) == 2 and precomputed[0] == user_prompt:
            self._last_system1_fast_path_decision = precomputed[1]
            return precomputed[1]
        if (
            getattr(s1_eng, "_last_decision_text", None) == user_prompt
            and getattr(s1_eng, "_last_decision", None) is not None
        ):
            s1_dec = getattr(s1_eng, "_last_decision", None)
            self._last_system1_fast_path_decision = s1_dec
            return s1_dec
        try:
            s1_dec = s1_eng.decide_with_context(
                user_prompt,
                world_state=self.world_state.get_state(),
            )
        except (AttributeError, TypeError):
            s1_dec = s1_eng.decide(user_prompt)
        self._last_system1_fast_path_decision = s1_dec
        return s1_dec

    def _prepare_turn_context(
        self,
        prompt: str,
        session_language: str,
        trace_id: str,
    ) -> Tuple[Optional[str], str, str]:
        """Build transient world/memory context, append clean user prompt to history, and resolve model."""
        latency_trace.mark(trace_id, "agent.context_start")
        survival_override = self.check_survival_drives()
        words = split_companion_suffix(prompt)[0]
        world_context = self.world_state.inject_world_state("").strip()
        memory_context = self._get_world_memory_context(words)
        if memory_context:
            world_context = f"{world_context}\n\n{memory_context}"
        in_english = self._translate_prompt_for_llm(
            prompt, session_language, event_type=getattr(self, "_active_event_type", None)
        )
        self._append_history("user", prompt, bridge=in_english, event=bool(getattr(self, "_active_event_type", None)))
        self._turn_words = (words, split_companion_suffix(in_english)[0])
        self._turn_role = infer_prompt_role(words)
        try:
            active_model = self._get_active_persona_model(prompt)
        except TypeError:
            active_model = self._get_active_persona_model()
        latency_trace.mark(trace_id, "agent.context_done", {"model": active_model})
        return survival_override, world_context, active_model

    def attach_eyes(self, look: Callable[[], Dict[str, Any]], make_way: Callable[[], None]) -> None:
        """``look`` tells what the camera shows, ``make_way`` ends a look the robot takes for itself: the PC answers one request at a time."""
        self.world_state.look = look
        self._make_way = make_way

    def _bind_speaker(self, speaker: Optional[str]) -> None:
        """Whose words these are. When that is not known they are nobody's, and not those of whoever spoke before."""
        name = str(speaker or "").strip()
        self.world_state.update_state({"speaker": "" if name.lower() in {"unknown", "none"} else name})

    @staticmethod
    def _actions_handled_speech(actions: Sequence[Dict[str, Any]]) -> bool:
        """Return True if an executed tool (e.g. speak or voiced express_emotion) already emitted TTS."""
        for action in actions or ():
            if not isinstance(action, dict):
                continue
            tool = str(action.get("tool") or "").strip().lower()
            result = action.get("result")
            if isinstance(result, dict):
                if result.get("success") is False:
                    continue
            elif isinstance(result, str):
                low = result.strip().lower()
                if low.startswith(("error", "expression failed", "expression skipped", "expression parameter error")):
                    continue
            if tool == "speak":
                return True
            if tool == "express_emotion":
                args = action.get("args")
                if isinstance(args, dict) and str(args.get("text") or "").strip():
                    return True
        return False

    @staticmethod
    def _sentence_language(sentence: str, index: int, before: str) -> str:
        """Each sentence gets the voice of its own language: "Merhaba! How are you today?" has two.

        One or two words in the middle ("Okay.", a film title) do not change the voice.
        """
        if index > 0 and len(sentence.split()) < 3:
            return before
        try:
            from modules.voice.speak.services.lang_detect import detect_text_language

            return detect_text_language(sentence, default=before)
        except Exception:
            return before

    def _make_sentence_callback(
        self,
        session_language: str,
        trace_id: str,
        stream_state: Dict[str, Any],
        event_type: Optional[str] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Optional[Callable[[str, int], None]]:
        arbiter = getattr(self, "speech_arbiter", None)
        if arbiter is None or getattr(arbiter, "_speak_fn", None) is None:
            return None
        speech_tone = self._current_speech_tone()
        bridge_active = (
            hasattr(self, "_bridge_translation_active")
            and self._bridge_translation_active(session_language, event_type=event_type)
        )
        target_lang = (
            self._effective_response_language(session_language)
            if hasattr(self, "_effective_response_language")
            else session_language
        )
        spoken_lang = {"value": target_lang}

        def speak_sentence(sentence: str, index: int) -> None:
            if callable(cancel_check) and cancel_check():
                return
            try:
                from modules.ai_provider.services.tags import strip_speech_control_artifacts

                sentence = strip_speech_control_artifacts(sentence)
            except Exception:
                sentence = str(sentence or "").strip()
            if not sentence:
                return
            if bridge_active and sentence and hasattr(self, "_translate_output_from_llm"):
                sentence = self._translate_output_from_llm(
                    sentence, session_language, event_type=event_type
                )
                try:
                    from modules.ai_provider.services.tags import strip_speech_control_artifacts

                    sentence = strip_speech_control_artifacts(sentence)
                except Exception:
                    sentence = str(sentence or "").strip()
            if not sentence or (callable(cancel_check) and cancel_check()):
                return
            if not bridge_active:
                spoken_lang["value"] = self._sentence_language(sentence, index, spoken_lang["value"])
            chunk_lang = spoken_lang["value"]
            voice_fn = getattr(self, "effective_tts_voice", None)
            voice_hint = voice_fn(chunk_lang) if callable(voice_fn) else None
            extra_kw: Dict[str, Any] = {"voice": voice_hint} if voice_hint else {}
            waiting = stream_state.get("waiting_word")
            if waiting is not None:
                waiting.answered()
            item_id = arbiter.enqueue_final_chunk(
                sentence,
                index=index,
                language=chunk_lang,
                tone=speech_tone,
                trace_id=trace_id,
                **extra_kw,
            )
            stream_state.setdefault("translated_chunks", []).append(sentence)
            if item_id:
                stream_state["spoken"] += 1

        return speak_sentence

    def _start_waiting_word(self, language: str, trace_id: str) -> Optional[WaitingWord]:
        """Say a word when nothing has been answered a second after the question ended."""
        engine = getattr(self, "system1_engine", None)
        arbiter = getattr(self, "speech_arbiter", None)
        if engine is None or arbiter is None or not getattr(engine, "filler_enabled", False):
            return None

        def say() -> None:
            text = engine.get_instant_filler(language=language)
            if text:
                voice = self.effective_tts_voice(language)
                arbiter.enqueue_system1_filler(text, language=language, voice=voice or "")
                latency_trace.mark(trace_id, "speech.waiting_word")

        heard_at = ((latency_trace.get(trace_id) or {}).get("metadata") or {}).get("heard_at")
        silent_for = max(0.0, time.time() - float(heard_at)) if heard_at else 0.0
        return WaitingWord(say, arbiter.cancel_filler, float(engine.filler_after_s) - silent_for)

    def _finalize_turn_memory(
        self, prompt: str, final_text: str, dialogue_entry: str, bridge: str = "", actions: Any = None
    ) -> None:
        """Record clean assistant reply, episodic dialogue, and world/social memory consolidation."""
        if forgot_something(actions):
            self._forget_in_history(self.tool_registry.erased)
            return
        if str(final_text or "").strip():
            self._append_history("assistant", str(final_text), bridge=bridge)
        self.memory.remember("dialogue", dialogue_entry)
        try:
            self.memory_consolidator.consolidate(split_companion_suffix(prompt)[0], speaker=self._current_speaker())
        except Exception:
            logger.debug("memory consolidation failed", exc_info=True)

    def _try_short_circuit_emotion_command(
        self,
        prompt: str,
        session_language: str,
        event_type: Optional[str],
        executed_actions: List[Dict[str, Any]],
        on_sentence: Optional[Callable[[str, int], None]],
    ) -> Optional[str]:
        """Short-circuit 1-2 word emotion imperatives via System 1 without calling Ollama."""
        if event_type:
            return None
        cfg = getattr(self, "config", None)
        agent_cfg = cfg.get("agent", {}) if isinstance(cfg, dict) and isinstance(cfg.get("agent"), dict) else {}
        explicit_flag = agent_cfg.get("emotion_command_shortcut")
        if explicit_flag is False:
            return None
        if explicit_flag is None and not self._is_real_ollama_client(getattr(self, "ollama_client", None)):
            return None
        try:
            from modules.autonomy.services.brain_parts.speech_react import SpeechReactMixin

            cmd = SpeechReactMixin._emotion_command_for_text(prompt)
            if not cmd:
                return None
            eff_lang = (
                self._effective_response_language(session_language)
                if hasattr(self, "_effective_response_language")
                else session_language
            )
            active_pid = getattr(self, "active_persona", None) or get_active_persona()
            reply_text = SpeechReactMixin._emotion_command_reply(cmd, eff_lang, persona_id=active_pid)
            tool_reg = getattr(self, "tool_registry", None)
            if tool_reg is not None:
                tool_args = {"emotion": cmd, "intensity": 0.85}
                exec_fn = getattr(tool_reg, "execute", None) or getattr(tool_reg, "execute_tool", None)
                if callable(exec_fn):
                    res = exec_fn("express_emotion", tool_args)
                    executed_actions.append({"tool": "express_emotion", "args": tool_args, "result": res})
            if callable(on_sentence) and reply_text:
                on_sentence(reply_text, 0)
            return reply_text
        except Exception as exc:
            logger.debug("Emotion command short-circuit skipped: %s", exc)
            return None

    def _is_standing_order(self, prompt: str) -> bool:
        commands = getattr(self, "basic_commands", None)
        return commands is not None and commands.is_standing_order(split_companion_suffix(prompt)[0]) is True

    def _try_basic_command(
        self, prompt: str, language: str, trace_id: str, stream_state: Dict[str, Any], on_sentence: Any
    ) -> Optional[Dict[str, Any]]:
        """Without the model: when its computer is off, and for "ben gelince ışığı yak", which needs no model."""
        try:
            done = self.basic_commands.answer(split_companion_suffix(prompt)[0], language)
        except Exception as exc:
            logger.warning("A simple command failed without the model: %s", exc)
            return None
        if done is None:
            return None
        logger.info("Done without the model: %s", done["text"])
        if callable(on_sentence):
            on_sentence(done["text"], 0)
        return self._finish_without_model(prompt, done["text"], done["actions"], trace_id, stream_state, "basic_command")

    def _finish_without_model(
        self, prompt: str, reply: str, actions: List[Dict[str, Any]], trace_id: str, stream_state: Dict[str, Any], how: str
    ) -> Dict[str, Any]:
        self._finalize_turn_memory(prompt, reply, f"User: {prompt} | Bot: {reply}")
        spoken = stream_state["spoken"] > 0
        latency_trace.mark(trace_id, "agent.done", {"steps": 1, "speech_handled": spoken, "short_circuit": how})
        if self.speech_arbiter._speak_fn is None:
            latency_trace.finish(trace_id, "done")
        return {
            "text": reply,
            "thoughts": f"Answered without the model ({how}).",
            "actions": actions,
            "plan": [],
            "model": "system1",
            "route": [],
            "subagents": [],
            "speech_handled": spoken,
            "trace_id": trace_id,
            "latency": latency_trace.get(trace_id),
        }

    def _run_turn_core(
        self,
        prompt: str,
        *,
        bypass_cooldown: bool,
        language: Optional[str],
        speaker: Optional[str],
        native_tools: bool,
        trace_id: Optional[str],
        progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
        event_type: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        self._bind_speaker(speaker)
        someone_waits = event_type is None and not self._is_ack_suppressed()  # a person never gets silence instead
        if not self._try_enter_turn(prompt, bypass_cooldown=bypass_cooldown or someone_waits):
            return None

        if someone_waits and self._make_way is not None:
            self._make_way()
        previous_hook = self.tool_registry.status_hook
        meta: Dict[str, Any] = {"component": "agent_core"}
        if event_type:
            meta["event"] = event_type
        else:
            meta["language"] = language or ""
        trace_id = latency_trace.ensure(trace_id, meta)
        if event_type:
            latency_trace.mark(trace_id, "agent.event_request", {"event": event_type, "chars": len(prompt)})
        else:
            latency_trace.mark(trace_id, "agent.request", {"chars": len(prompt), "native_tools": native_tools})

        autonomy_client = getattr(self, "autonomy_client", None)
        if autonomy_client and hasattr(autonomy_client, "set_expression_event"):
            try:
                ev_name = f"agent.event.{event_type}" if event_type else "agent.thinking"
                autonomy_client.set_expression_event(ev_name, {"trace_id": trace_id})
            except Exception:
                pass

        session_language = self._normalize_session_language(language)
        effective_language = (
            self._effective_response_language(session_language)
            if hasattr(self, "_effective_response_language")
            else session_language
        )
        progress_token = self.progress_manager.new_request(language=effective_language)
        self._active_progress_token = progress_token
        request_id = uuid.uuid4().hex
        self._active_system1_request_id = request_id
        callback = self._build_progress_callback(progress_token, progress_cb)
        self.tool_registry.status_hook = callback
        if not event_type:
            self.tool_registry.heard_before = self.tool_registry.heard
        self.tool_registry.heard = "" if event_type else split_companion_suffix(prompt)[0]

        turn_token = uuid.uuid4().hex
        cancel_event = threading.Event()
        start_persona_epoch = int(getattr(self, "_external_persona_epoch", 0) or 0)
        with self._ensure_turn_state_lock():
            self._active_turn_token = turn_token
            self._active_turn_cancel = cancel_event
            self._active_turn_thread_id = threading.get_ident()
            self._just_cancelled_until = 0.0
        cancel_check = lambda: self._is_turn_cancelled(turn_token, cancel_event, start_persona_epoch)
        stream_state: Dict[str, Any] = {"spoken": 0, "translated_chunks": []}
        executed_actions: List[Dict[str, Any]] = []
        on_sentence = None

        try:
            if someone_waits:
                MODEL_QUEUE.person_asks(turn_token)
            self._active_event_type = event_type
            self._active_response_language = effective_language
            self._active_bridge_translation = (
                hasattr(self, "_bridge_translation_active")
                and self._bridge_translation_active(session_language, event_type=event_type)
            )
            is_short_fast = self._should_fast_path(prompt, native_tools=False)
            use_fast_path = bool(native_tools) or is_short_fast
            self._record_system1_latency(trace_id)

            ack_suppressed = bool(event_type) or self._is_ack_suppressed()
            custom_ack = ""
            if not ack_suppressed:
                s1_eng = getattr(self, "system1_engine", None)
                if s1_eng and getattr(s1_eng, "enabled", True):
                    try:
                        if not use_fast_path:
                            custom_ack = s1_eng.get_instant_filler(language=effective_language)
                        s1_dec = self._resolve_turn_system1_decision(prompt, s1_eng)
                        if s1_dec is not None:
                            self._bind_system1_action_request(s1_dec, request_id)
                        if s1_dec and hasattr(self.world_state, "update_system1_state"):
                            self.world_state.update_system1_state(s1_dec)
                        if s1_dec and s1_dec.affective_event in {
                            "user_praise", "user_rude", "joy", "anger", "disgust", "fear", "curiosity", "sadness",
                        }:
                            reaction = s1_eng.get_affective_reaction(
                                s1_dec.affective_event,
                                urgency=float(getattr(s1_dec, "urgency_score", 0.0) or 0.0),
                            )
                            if autonomy_client and hasattr(autonomy_client, "set_expression_event"):
                                autonomy_client.set_expression_event("agent.affect", reaction)
                    except Exception:
                        pass

            on_sentence = self._make_sentence_callback(
                session_language, trace_id, stream_state, event_type=event_type, cancel_check=cancel_check
            )
            if on_sentence is not None and someone_waits and use_fast_path:
                stream_state["waiting_word"] = self._start_waiting_word(effective_language, trace_id)
            self._turn_waiting_word = stream_state.get("waiting_word")

            short_emotion_reply = self._try_short_circuit_emotion_command(
                prompt, session_language, event_type, executed_actions, on_sentence
            )
            if short_emotion_reply is not None:
                return self._finish_without_model(
                    prompt, short_emotion_reply, executed_actions, trace_id, stream_state, "emotion_command"
                )

            basic, provider_error = None, None
            if event_type is None and (self._model_was_just_gone() or self._is_standing_order(prompt)):
                basic = self._try_basic_command(prompt, effective_language, trace_id, stream_state, on_sentence)
            if basic is None:
                provider_error = self._check_provider_availability()
            if provider_error and event_type is None:
                basic = self._try_basic_command(prompt, effective_language, trace_id, stream_state, on_sentence)
            if basic is not None:
                return basic
            if provider_error:
                latency_trace.finish(trace_id, str(provider_error.get("error") or "provider_unavailable"))
                out = {**provider_error, "trace_id": trace_id}
                if event_type:
                    out["text"] = ""
                return out

            self.progress_manager.emit_ack(
                progress_token,
                custom_text=custom_ack,
                speak=bool(not ack_suppressed and not use_fast_path),
            )
            survival_override, world_context, active_model = self._prepare_turn_context(
                prompt, session_language, trace_id
            )

            final_text = ""
            total_steps = 0
            subagent_reports: List[Dict[str, Any]] = []
            messages: List[Dict[str, Any]] = []
            sent = 0

            use_tri_layer = bool(getattr(self, "tri_layer_enabled", False)) and not bool(native_tools) and not is_short_fast
            if use_tri_layer:
                try:
                    final_text, total_steps, subagent_reports = self._run_tri_layer(
                        prompt,
                        world_context,
                        survival_override,
                        active_model,
                        session_language,
                        progress_token,
                        callback,
                        on_sentence=on_sentence,
                        cancel_check=cancel_check,
                    )
                except TypeError:
                    final_text, total_steps, subagent_reports = self._run_tri_layer(
                        prompt,
                        world_context,
                        survival_override,
                        active_model,
                        session_language,
                        progress_token,
                        callback,
                        on_sentence=on_sentence,
                    )
                executed_actions = self._summarize_actions(subagent_reports)
            else:
                try:
                    messages = self._native_loop_messages(
                        session_language,
                        world_context=world_context,
                        survival_override=survival_override,
                    )
                except TypeError:
                    messages = self._native_loop_messages(session_language)
                sent = len(messages)
                self._look_before_answering(messages, executed_actions, event_type is None, cancel_check)
                try:
                    final_text, total_steps = self._run_native_history_loop(
                        active_model,
                        messages,
                        actions_out=executed_actions,
                        num_predict=getattr(self, "fast_path_num_predict", None) if is_short_fast else None,
                        on_sentence=on_sentence,
                        max_steps=(
                            getattr(self, "fast_path_max_steps", 2)
                            if is_short_fast
                            else getattr(self, "max_steps", 4)
                        ),
                        trace_id=trace_id,
                        cancel_check=cancel_check,
                    )
                except TypeError:
                    final_text, total_steps = self._run_native_history_loop(
                        active_model,
                        messages,
                        actions_out=executed_actions,
                        num_predict=getattr(self, "fast_path_num_predict", None) if is_short_fast else None,
                        on_sentence=on_sentence,
                        max_steps=(
                            getattr(self, "fast_path_max_steps", 2)
                            if is_short_fast
                            else getattr(self, "max_steps", 4)
                        ),
                        trace_id=trace_id,
                    )

            if cancel_check():
                if int(getattr(self, "_external_persona_epoch", 0) or 0) == start_persona_epoch:
                    if getattr(self, "_unwanted_turn", "") == turn_token:
                        self._close_unwanted(prompt, messages[sent:], stream_state["translated_chunks"])
                    elif someone_waits:  # what was said stays known; the next sentence often continues it
                        self._remember_tool_use(messages[sent:])
                    else:
                        self._drop_unanswered(prompt)
                latency_trace.finish(trace_id, "cancelled")
                return {
                    "ok": False,
                    "cancelled": True,
                    "text": "",
                    "thoughts": "Turn cancelled due to superseding input or persona switch.",
                    "actions": executed_actions,
                    "plan": [],
                    "model": active_model,
                    "route": self.last_routed_subagents,
                    "subagents": subagent_reports,
                    "speech_handled": False,
                    "trace_id": trace_id,
                    "latency": latency_trace.get(trace_id),
                }

            self._remember_tool_use(messages[sent:])
            written_answer = final_text
            emitted_chunks = list(stream_state.get("translated_chunks") or [])
            if (
                int(stream_state.get("spoken", 0) or 0) > 0
                and getattr(self, "_active_bridge_translation", False)
                and emitted_chunks
            ):
                final_text = " ".join(str(c).strip() for c in emitted_chunks if str(c).strip()).strip()
            elif final_text:
                try:
                    from modules.ai_provider.services.tags import strip_speech_control_artifacts

                    final_text = strip_speech_control_artifacts(final_text)
                except Exception:
                    pass
                if (
                    final_text
                    and getattr(self, "_active_bridge_translation", False)
                    and hasattr(self, "_translate_output_from_llm")
                ):
                    final_text = self._translate_output_from_llm(
                        final_text, session_language, event_type=event_type
                    )

            dialogue_entry = (
                f"Event({event_type}): {prompt} | Bot: {final_text}"
                if event_type
                else f"User: {prompt} | Bot: {final_text}"
            )
            self._finalize_turn_memory(prompt, final_text, dialogue_entry, bridge=written_answer, actions=executed_actions)

            speech_handled = (stream_state["spoken"] > 0) or self._actions_handled_speech(executed_actions)
            latency_trace.mark(
                trace_id,
                "agent.done",
                {"steps": total_steps, "speech_handled": speech_handled},
            )
            if self.speech_arbiter._speak_fn is None:
                latency_trace.finish(trace_id, "done")
            thoughts = (
                f"Agent reacted to {event_type} in {total_steps} internal steps."
                if event_type
                else f"Agent executed {total_steps} internal steps."
            )
            return {
                "text": final_text,
                "thoughts": thoughts,
                "actions": executed_actions,
                "forgot": forgot_something(executed_actions),
                "plan": [],
                "model": active_model,
                "route": self.last_routed_subagents,
                "subagents": subagent_reports,
                "speech_handled": speech_handled,
                "trace_id": trace_id,
                "latency": latency_trace.get(trace_id),
            }
        except Exception as exc:
            is_transport = getattr(self, "_is_provider_transport_error", None)
            if callable(is_transport) and is_transport(exc):
                if hasattr(self, "_mark_ollama_unavailable"):
                    self._mark_ollama_unavailable(exc)
                logger.warning(
                    "Agent turn skipped (%s unavailable): %s",
                    getattr(self, "llm_provider", "ollama"),
                    exc,
                )
                if event_type is None and not executed_actions and not stream_state["spoken"]:
                    basic = self._try_basic_command(prompt, effective_language, trace_id, stream_state, on_sentence)
                    if basic is not None:
                        return basic
                latency_trace.finish(trace_id, "ollama_unavailable", {"detail": repr(exc)})
                return self._provider_unavailable_payload(
                    session_language=session_language,
                    event_type=event_type,
                    reason=str(exc),
                    trace_id=trace_id,
                    half_said=stream_state["spoken"] > 0,
                )
            latency_trace.finish(trace_id, "failed", {"detail": repr(exc)})
            raise
        finally:
            MODEL_QUEUE.person_is_answered(turn_token)
            waiting = stream_state.get("waiting_word")
            if waiting is not None:
                waiting.answered()
            with self._ensure_turn_state_lock():
                if getattr(self, "_active_turn_token", "") == turn_token:
                    self._active_turn_token = ""
                    self._active_turn_cancel = None
                if getattr(self, "_active_turn_thread_id", None) == threading.get_ident():
                    self._active_turn_thread_id = None
            self.progress_manager.emit_final(progress_token)
            self.tool_registry.status_hook = previous_hook
            self._active_progress_token = ""
            self._active_system1_request_id = ""
            self._active_event_type = None
            self._active_bridge_translation = False
            self._active_response_language = ""
            self._exit_turn()

    def step(
        self,
        user_prompt: str = "",
        progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
        language: Optional[str] = None,
        speaker: Optional[str] = None,
        native_tools: bool = False,
        trace_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        if speaker is None and isinstance(progress_cb, str):
            speaker = progress_cb
            progress_cb = None
        return self._run_turn_core(
            user_prompt,
            bypass_cooldown=False,
            language=language,
            speaker=speaker,
            native_tools=native_tools,
            trace_id=trace_id,
            progress_cb=progress_cb,
            event_type=None,
        )

    def step_event(
        self,
        event_type: str,
        event_prompt: str,
        language: Optional[str] = None,
        speaker: Optional[str] = None,
        trace_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Event-driven step that bypasses cooldown but not active-turn safety."""
        return self._run_turn_core(
            event_prompt,
            bypass_cooldown=True,
            language=language,
            speaker=speaker,
            native_tools=False,
            trace_id=trace_id,
            progress_cb=None,
            event_type=event_type,
        )

