from __future__ import annotations

from contextlib import nullcontext
import datetime
import logging
import random
import threading
import time
from typing import Any, Dict, Optional

logger = logging.getLogger("autonomy")


class DecisionMixin:
    """Think loop, idle actions, sleep cycles and agentic decision making."""

    config: Dict[str, Any]
    state: Dict[str, Any]
    mood: Any
    memory: Any
    client: Any
    agent: Any
    relationship_memory: Any
    world_memory: Any
    _last_idle_action: float
    _last_agentic_ts: float
    _last_alone_appraisal_ts: float
    _last_darkness_appraisal_ts: float
    _agentic_decision_in_progress: bool
    _agentic_decision_lock: Any
    _worker_executor: Any

    def _think(self) -> None:
        now = time.time()
        self._ensure_timeline_day()
        self._refresh_rfid_authorization()

        if self._companion_paused() and not self.state.get("is_sleeping"):
            try:
                op = self.client.get_operational_mode()
                from ..brain import _PAUSED_OPERATIONAL
                if str(op).strip().lower() in _PAUSED_OPERATIONAL:
                    self.state["is_sleeping"] = str(op).strip().lower() == "sleep"
            except Exception:
                pass

        self._check_sleep_cycle()
        if self.state["is_sleeping"]:
            if random.random() < 0.1:
                self.client.set_neopixel("breathe", emotions=["neutral"], duration=2.0)

            self._check_dream_cycle(now)
            return

        self.mood.update()
        self._sync_emotion()
        self._liveliness_tick(now)

        # ── System 1 reflexes ─────────────────────────────────────────
        self._think_system1_reflexes()

        self._update_companion_needs(now)
        self._maybe_tick_companion_life_loop(now)

        if random.random() < 0.4:
            self._perform_micro_movement()

        self._maybe_scan_for_owner()
        self._check_owner_presence_appraisal(now)
        self._forward_visual_events_to_agent()

        agentic_busy = bool(getattr(self, "_agentic_decision_in_progress", False))
        conversation_active = bool(getattr(self, "_speech_busy", False)) or (
            not agentic_busy
            and (
                bool(hasattr(self, "_robot_is_speaking") and self._robot_is_speaking())
                or bool(getattr(getattr(self, "agent", None), "is_busy", False))
            )
        )
        if conversation_active:
            self.state["last_interaction"] = max(float(self.state.get("last_interaction", 0.0) or 0.0), now)
            self.state["is_bored"] = False
            time_since_interaction = 0.0
        else:
            boredom_threshold = self.config.get("defaults", {}).get("boredom_threshold_s", 20)
            time_since_interaction = now - self.state["last_interaction"]
            if time_since_interaction > boredom_threshold:
                if not self.state["is_bored"]:
                    logger.info("Robot is bored.")
                    self.state["is_bored"] = True
                    self.mood.modify("curiosity", 10)
                    self.memory.add_event("I became bored because nothing happened for a while.")
                idle_cfg = self.config.get("behaviors", {}).get("idle_tree", {})
                idle_interval = float(idle_cfg.get("interval_s", 6.0))
                if now - self._last_idle_action >= idle_interval:
                    agentic_enabled = bool(idle_cfg.get("fallback_to_llm", True)) or bool(
                        self.config.get("agentic", {}).get("enabled", True)
                    )
                    if agentic_enabled and self._should_agentic_decision(now):
                        if self._submit_agentic_decision("boredom"):
                            self._last_agentic_ts = now
                            self._last_idle_action = now
            else:
                self.state["is_bored"] = False

        alone_threshold = float(self.config.get("defaults", {}).get("alone_threshold_s", 120))
        if time_since_interaction > alone_threshold and (now - self._last_alone_appraisal_ts) > alone_threshold:
            if self.appraise_event("alone_too_long", emit=True):
                self._last_alone_appraisal_ts = now

        self._run_companion_rituals(now)
        self._run_companion_proactive(now)

    def _think_system1_reflexes(self) -> None:
        """Process the latest speech/input through System 1 for reflexive actions."""
        s1_engine = getattr(self, "system1_engine", None)
        if s1_engine is None or not getattr(s1_engine, "enabled", False) or not (
            getattr(s1_engine, "is_available", False) or getattr(s1_engine, "_is_available", False)
        ):
            return

        last_speech = self.state.get("last_speech_text", "")
        if not last_speech:
            return

        # Prevent re-processing the same utterance
        processed_marker = self.state.get("_system1_last_processed", "")
        if processed_marker == last_speech:
            return
        self.state["_system1_last_processed"] = last_speech

        try:
            # Get visual context if available
            visual_ctx = None
            if hasattr(self, "scene_register") and self.scene_register is not None:
                try:
                    visual_ctx = self.scene_register.get_scene_summary()
                except Exception:
                    pass

            t0 = time.monotonic()
            decision = s1_engine.decide_with_context(last_speech, visual_context=visual_ctx)
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            if decision is None:
                return
            self.state["system1_last_decision"] = decision
            self.state["system1_last_inference_ms"] = round(
                float(getattr(decision, "inference_ms", None) or elapsed_ms), 2
            )
            if getattr(self, "agent", None) is not None:
                try:
                    self.agent._precomputed_system1_decision = (last_speech, decision)
                except Exception:
                    pass

            # 1. Emergency → SpinalCord reflex
            if s1_engine.is_emergency_decision(decision):
                spinal = getattr(self, "spinal_cord", None)
                if spinal and hasattr(spinal, "observe_voice_emergency"):
                    spinal.observe_voice_emergency(decision)
                else:
                    # Fallback: direct emergency stop via client
                    try:
                        self.client.push_interaction_event("motor.stop", {"priority": "emergency", "source": "system1"})
                    except Exception:
                        pass

            # 2. Affective event → mood deltas (config-scaled)
            deltas = s1_engine.get_mood_deltas(decision)
            for axis, delta in deltas.items():
                if axis.endswith("_satisfy"):
                    real_axis = axis.replace("_satisfy", "")
                    if hasattr(self.mood, "satisfy_need"):
                        self.mood.satisfy_need(real_axis, abs(delta))
                else:
                    self.mood.modify(axis, delta)

            # 3. Camera target → curiosity boost
            if decision.target_module == "camera":
                self.mood.modify("curiosity", 15)
                self.memory.add_event("System 1 detected a camera-related request, boosting curiosity.")

            # 4. Mark urgency in state for other components
            self.state["system1_last_urgency"] = decision.urgency_score
            is_urgent = getattr(s1_engine, "is_urgent", None)
            if callable(is_urgent):
                high_urgency = bool(is_urgent(decision))
            else:
                s1_cfg = self.config.get("tri_layer", {}).get("system1", {})
                urgency_cfg = s1_cfg.get("urgency", {}) if isinstance(s1_cfg, dict) else {}
                threshold = float(urgency_cfg.get("high_threshold", 1.5))
                high_urgency = float(decision.urgency_score) >= threshold
            self.state["system1_last_high_urgency"] = high_urgency
            self.state["system1_last_decision_ts"] = time.time()
            self.state["system1_last_target"] = decision.target_module
            self.state["system1_last_affect"] = decision.affective_event

        except Exception as exc:
            logger.debug("System 1 reflex processing failed: %s", exc)

    def handle_system1_vision_event(self, event_type: str, payload: Dict[str, Any]) -> bool:
        """Use confident face-emotion events as bounded System 1 affect inputs."""
        s1_engine = getattr(self, "system1_engine", None)
        if s1_engine is None or not getattr(s1_engine, "enabled", False) or not (
            getattr(s1_engine, "is_available", False) or getattr(s1_engine, "_is_available", False)
        ):
            return False
        tri_cfg = self.config.get("tri_layer", {}) if isinstance(self.config.get("tri_layer"), dict) else {}
        s1_cfg = tri_cfg.get("system1", {}) if isinstance(tri_cfg.get("system1"), dict) else {}
        affect_cfg = s1_cfg.get("affective", {}) if isinstance(s1_cfg.get("affective"), dict) else {}
        if not affect_cfg.get("vision_events", True) or not affect_cfg.get("face_emotion_events", True):
            return False
        event_name = str(event_type or "").strip().lower()
        if event_name not in {"face_emotion", "owner_seen", "new_person", "hazard_detected", "scene_changed"}:
            return False
        if not isinstance(payload, dict):
            return False

        min_confidence = float(affect_cfg.get("vision_event_min_confidence", 0.80))
        is_face_event = event_name == "face_emotion"
        try:
            confidence = float(payload.get("confidence", 0.0 if is_face_event else 1.0))
        except (TypeError, ValueError):
            return False
        emotion = str(payload.get("emotion", "")).strip().lower()
        if confidence < min_confidence or (is_face_event and emotion in {"", "neutral"}):
            return False
        person = str(payload.get("name", "unknown") or "unknown").strip().lower()
        cooldown_s = max(0.0, float(affect_cfg.get("vision_event_cooldown_s", 8.0)))
        now = time.time()
        marker = f"{event_name}:{person}:{emotion}"
        event_lock = getattr(self, "_system1_vision_event_lock", None)
        if event_lock is None:
            event_lock = threading.Lock()
            self._system1_vision_event_lock = event_lock
        with event_lock:
            recent = self.state.get("_system1_vision_event_times", {})
            last_seen = float(recent.get(marker, 0.0)) if isinstance(recent, dict) else 0.0
            if now - last_seen < cooldown_s:
                return False
            recent = dict(recent) if isinstance(recent, dict) else {}
            recent[marker] = now
            self.state["_system1_vision_event_times"] = recent

        text = self._system1_vision_event_text(event_name, payload, emotion)
        try:
            visual_context = payload.get("context")
            if isinstance(visual_context, dict):
                visual_context = visual_context.get("summary", "")
            if not visual_context:
                visual_context = f"yüz ifadesi: {emotion}" if is_face_event else text
            decision = s1_engine.decide_with_context(text, visual_context=str(visual_context))
            if decision is None:
                return False
            self.state["system1_last_vision_decision"] = {
                "event_type": event_name,
                "target": decision.target_module,
                "target_confidence": decision.module_confidence,
                "urgency": decision.urgency_score,
                "affect": decision.affective_event,
                "affect_confidence": decision.affect_confidence,
                "timestamp": now,
            }
            if is_face_event:
                affect_threshold = float(affect_cfg.get("vision_event_min_affect_confidence", min_confidence))
                if decision.affective_event not in {"user_praise", "user_rude"}:
                    return False
                if float(decision.affect_confidence) < affect_threshold:
                    return False
                self.mood.apply_affective_event(decision.affective_event)
                self.state["system1_last_vision_affect"] = {
                    "emotion": emotion,
                    "event": decision.affective_event,
                    "confidence": decision.affect_confidence,
                    "timestamp": now,
                }
            return True
        except Exception as exc:
            logger.debug("System 1 vision affect processing failed: %s", exc)
            return False

    @staticmethod
    def _system1_vision_event_text(event_type: str, payload: Dict[str, Any], emotion: str = "") -> str:
        if event_type == "face_emotion":
            return f"Kullanıcının yüz ifadesinde {emotion} duygusu algılandı."
        if event_type == "owner_seen":
            return f"Kamera sahibimin göründüğünü algıladı: {str(payload.get('name', '') or '')[:40]}"
        if event_type == "new_person":
            return f"Kamerada yeni bir kişi algılandı: {str(payload.get('name', '') or '')[:40]}"
        if event_type == "hazard_detected":
            hazards = payload.get("hazards", [])
            return f"Görüntüde olası tehlike algılandı: {str(hazards)[:120]}"
        context = payload.get("context", {})
        summary = context.get("summary", "") if isinstance(context, dict) else str(context or "")
        return f"Görüntüde sahne değişti: {str(summary or payload.get('reason', ''))[:120]}"

    def _check_darkness_appraisal(self, now: float) -> None:
        sleep_cfg = self.config.get("behaviors", {}).get("sleep", {})
        if not sleep_cfg.get("enabled"):
            return
        hour = datetime.datetime.now().hour
        start = int(sleep_cfg.get("start_hour", 3))
        end = int(sleep_cfg.get("end_hour", 6))
        if start > end:
            dark = hour >= start or hour < end
        else:
            dark = start <= hour < end
        if not dark:
            return
        if (now - self._last_darkness_appraisal_ts) < 300:
            return
        if self.appraise_event("darkness", emit=False):
            self._last_darkness_appraisal_ts = now

    def _should_agentic_decision(self, now: float) -> bool:
        cfg = self.config.get("agentic", {}) if isinstance(self.config.get("agentic"), dict) else {}
        if not cfg.get("enabled", True):
            return False
        min_interval = float(cfg.get("min_interval_s", 45.0))
        if now - self._last_agentic_ts < min_interval:
            return False
        triggers = cfg.get("triggers", {}) if isinstance(cfg.get("triggers"), dict) else {}
        needs = self.mood.get_needs() if hasattr(self.mood, "get_needs") else {}
        if float(needs.get("social", 0)) >= float(triggers.get("social_need", 72)):
            return True
        if float(needs.get("stimulation", 0)) >= float(triggers.get("stimulation_need", 68)):
            return True
        if float(self.mood.state.get("energy", 100) or 100) <= float(triggers.get("low_energy", 25)):
            return True
        if float(needs.get("rest", 100)) <= float(triggers.get("low_rest", 22)):
            return True
        return random.random() < float(cfg.get("fallback_random_chance", 0.12))

    def _resolve_social_db(self):
        if hasattr(self, "_social_db") and callable(self._social_db):
            return self._social_db()
        return getattr(self, "social_db", None) or getattr(self.mood, "_social_db", None)

    def _mood_trend_summary(self) -> str:
        db = self._resolve_social_db()
        if db is None:
            return ""
        try:
            rows = db.mood_snapshots.recent(limit=5)
            if len(rows) < 2:
                return ""
            latest = rows[0]
            oldest = rows[-1]
            dh = float(latest.get("happiness", 0)) - float(oldest.get("happiness", 0))
            de = float(latest.get("energy", 0)) - float(oldest.get("energy", 0))
            return f"mood_trend happiness {dh:+.0f}, energy {de:+.0f} over {len(rows)} snapshots"
        except Exception:
            return ""

    def _last_sighting_summary(self, speaker: str = "") -> str:
        db = self._resolve_social_db()
        if db is None:
            return ""
        try:
            rows = db.sightings.recent(limit=3)
            if not rows:
                return ""
            last = rows[0]
            ago = int(max(0, time.time() - float(last.get("ts", 0))))
            return f"last sighting {ago}s ago (person_id={last.get('person_id', '?')})"
        except Exception:
            return ""

    def _try_begin_agentic_decision(self) -> bool:
        """Reserve the single agentic-decision worker slot."""
        lock = getattr(self, "_agentic_decision_lock", None)
        if lock is None:
            if getattr(self, "_agentic_decision_in_progress", False):
                return False
            self._agentic_decision_in_progress = True
            self._agentic_decision_started_at = time.time()
            return True
        with lock:
            if getattr(self, "_agentic_decision_in_progress", False):
                return False
            self._agentic_decision_in_progress = True
            self._agentic_decision_started_at = time.time()
            return True

    def _finish_agentic_decision(self) -> None:
        """Release the single agentic-decision worker slot."""
        lock = getattr(self, "_agentic_decision_lock", None)
        if lock is None:
            self._agentic_decision_in_progress = False
            self._agentic_decision_started_at = 0.0
            return
        with lock:
            self._agentic_decision_in_progress = False
            self._agentic_decision_started_at = 0.0

    def _dispatch_agent_step_event(
        self,
        event_type: str,
        prompt: str,
        *,
        trace_id: Optional[str] = None,
    ) -> None:
        """Run agent.step_event off the main brain loop when worker executor is available."""
        agent_svc = getattr(self, "agent", None)
        if agent_svc is None or not hasattr(agent_svc, "step_event"):
            return

        def _run() -> None:
            t0 = time.monotonic()
            try:
                if trace_id:
                    agent_svc.step_event(event_type, prompt, trace_id=trace_id)
                else:
                    agent_svc.step_event(event_type, prompt)
                self.state["agent_last_latency_ms"] = round((time.monotonic() - t0) * 1000.0, 2)
            except Exception as exc:
                logger.debug("Agent step_event (%s) failed: %s", event_type, exc)

        executor = getattr(self, "_worker_executor", None)
        if executor is not None:
            try:
                executor.submit(_run)
                return
            except Exception:
                pass
        _run()

    def _submit_agentic_decision(self, reason: str = "boredom", context_note: str = "") -> bool:
        """Start one agentic decision if none is already running."""
        if not self._try_begin_agentic_decision():
            return False
        try:
            executor = getattr(self, "_worker_executor", None)
            if executor is not None:
                executor.submit(self._make_agentic_decision, reason, context_note)
            else:
                self._make_agentic_decision(reason=reason, context_note=context_note)
            return True
        except Exception:
            self._finish_agentic_decision()
            raise

    def _make_agentic_decision(self, reason: str = "boredom", context_note: str = "") -> None:
        try:
            if not self.config.get("llm", {}).get("enabled", False):
                return
    
            events = "\n".join(self.memory.get_recent_events())
            social_context = self.relationship_memory.build_social_context(
                current_speaker=str(self.state.get("last_speaker") or "")
            )
            pref_summary = self._preference_summary()
            habits_summary = self._habits_summary() if hasattr(self, "_habits_summary") else ""
            activity = self._recent_companion_activity_summary()
            needs = self.mood.get_needs() if hasattr(self.mood, "get_needs") else {}
            mood_trend = self._mood_trend_summary()
            sighting = self._last_sighting_summary(str(self.state.get("last_speaker") or ""))

            # Peripheral Vision Scene Summary
            scene_summary = ""
            if hasattr(self, "scene_register") and self.scene_register is not None:
                try:
                    scene_summary = self.scene_register.get_scene_summary()
                except Exception as s_exc:
                    logger.debug("Failed getting scene summary: %s", s_exc)

            situation = "You are currently IDLE with unmet needs."
            if reason == "vision":
                situation = f"You just noticed something visually: {context_note}"
            elif reason == "audio":
                situation = f"You just heard something: {context_note}"
            elif reason == "social":
                situation = f"Social context update: {context_note}"
            elif reason == "memory":
                situation = f"You just remembered something: {context_note}"

            env_text = f"Environment (Peripheral Vision):\n{scene_summary}\n\n" if scene_summary else ""
            pref_text = f"Preferences: {pref_summary}\n" if pref_summary else ""
            habits_text = f"Habits & Patterns: {habits_summary}\n" if habits_summary else ""
            act_text = f"Recent activity: {activity}\n" if activity else ""

            prompt = (
                f"{situation}\n"
                f"Internal State:\n"
                f"- Happiness: {int(self.mood.state['happiness'])}/100, Energy: {int(self.mood.state['energy'])}/100, "
                f"Curiosity: {int(self.mood.state['curiosity'])}/100\n"
                f"- Needs: social={needs.get('social', 0)}, stimulation={needs.get('stimulation', 0)}, "
                f"rest={needs.get('rest', 0)}\n"
                f"Recent Events:\n{events}\n\n"
                f"{env_text}"
                f"{social_context}\n"
                f"{pref_text}"
                f"{habits_text}"
                f"{act_text}"
                f"{mood_trend}\n{sighting}\n\n"
                f"Runtime tools will be provided separately by Agent Core. Use only those tool schemas; "
                f"never invent tool names or arguments. Prefer one safe, small action. "
                f"For embodied reactions, prefer express_emotion or speak when available. "
                f"For lighting, use set_lights only with its schema. "
                f"Do not use raw movement or laser actions. "
                f"Act first through a tool when action is needed, then keep any final text brief."
            )

            try:
                if self.agent:
                    agent_mem = getattr(self.agent, "memory", None)
                    if agent_mem is not None and hasattr(agent_mem, "remember"):
                        agent_mem.remember("agentic_decision", "I got bored so I decided to act on my own.")
                    t0 = time.monotonic()
                    suppress_fn = getattr(self.agent, "suppress_ack", None)
                    ctx = suppress_fn() if hasattr(self.agent, "_run_turn_core") and callable(suppress_fn) else nullcontext()
                    with ctx:
                        res = self.agent.step(prompt)
                    self.state["agent_last_latency_ms"] = round((time.monotonic() - t0) * 1000.0, 2)
                    if isinstance(res, dict):
                        # Free-plan orchestration through BehaviorComposer
                        plan_payload = res.get("plan") if isinstance(res.get("plan"), dict) else None
                        if plan_payload is None and any(k in res for k in ("look", "posture", "vocal_sound", "wake_when")):
                            plan_payload = res

                        if plan_payload and hasattr(self, "behavior_composer") and self.behavior_composer is not None:
                            try:
                                self.behavior_composer.execute_plan(plan_payload)
                            except Exception as comp_exc:
                                logger.warning("BehaviorComposer execution failed: %s", comp_exc)

                        actions = res.get("actions") if isinstance(res.get("actions"), list) else []
                        action_tools = {
                            str(action.get("tool", "")).strip().lower()
                            for action in actions
                            if isinstance(action, dict)
                        }
                        voice_action_used = bool(res.get("speech_handled")) or bool(
                            action_tools.intersection({"speak", "express_emotion", "set_emotion"})
                        )
                        for action in actions:
                            if not isinstance(action, dict):
                                continue
                            if str(action.get("tool", "")).strip().lower() != "queue_action":
                                continue
                            args = action.get("args") if isinstance(action.get("args"), dict) else {}
                            if str(args.get("action_type", "")).strip().lower() == "speak":
                                voice_action_used = True
                                break

                        final_text = str(res.get("text") or "").strip()
                        if final_text and not voice_action_used and not (plan_payload and plan_payload.get("say")):
                            self._speak_with_mood(final_text)
                        if final_text or actions or plan_payload:
                            self.appraise_event("command_ok", emit=False)
                else:
                    logger.warning("Agent Core is disabled. Cannot make native decision.")
            except Exception as exc:
                logger.error("Agentic decision failed natively: %s", exc)
                self.appraise_event("command_failed", emit=False)
        finally:
            self._finish_agentic_decision()
    def _check_dream_cycle(self, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """Run nightly memory pruning, consolidation, and episodic dream reflection."""
        now_ts = float(now if now is not None else time.time())
        last_prune = float(self.state.get("last_memory_prune_ts", 0) or 0)
        if now_ts - last_prune <= 3600:
            return None

        logger.info("Dream Cycle: Pruning and consolidating memories...")
        mem_lock = getattr(self, "_memory_write_lock", None)
        prune_res: Dict[str, Any] = {}
        cons_res: Dict[str, Any] = {}
        reflection_res: Optional[Dict[str, Any]] = None
        try:
            if mem_lock is not None:
                with mem_lock:
                    prune_res = self.world_memory.prune_unimportant_memories() or {}
                    cons_res = self.world_memory.consolidate_memories() or {}
            else:
                prune_res = self.world_memory.prune_unimportant_memories() or {}
                cons_res = self.world_memory.consolidate_memories() or {}
            logger.info(
                f"Dream Cycle complete. Pruned: {prune_res.get('deleted', 0)}, "
                f"Consolidated: {cons_res.get('consolidated', 0)}"
            )
        except Exception as exc:
            logger.error(f"Dream cycle failed: {exc}")

        try:
            reflection_res = self._run_dream_reflection(prune_res=prune_res, cons_res=cons_res)
        except Exception as r_exc:
            logger.debug("Dream reflection skipped in dream cycle: %s", r_exc)

        try:
            social_db = getattr(self, "social_db", None)
            if social_db is not None and hasattr(social_db, "purge_old_data"):
                p_res = social_db.purge_old_data(max_age_days=7.0)
                logger.info("Dream Cycle: Purged SocialDB events: %s", p_res)
        except Exception as p_exc:
            logger.debug("SocialDB purge skipped in dream cycle: %s", p_exc)

        self.state["last_memory_prune_ts"] = now_ts
        return {
            "pruned": prune_res.get("deleted", 0) if isinstance(prune_res, dict) else 0,
            "consolidated": cons_res.get("consolidated", 0) if isinstance(cons_res, dict) else 0,
            "reflection": reflection_res,
        }

    def _run_dream_reflection(
        self,
        prune_res: Optional[Dict[str, Any]] = None,
        cons_res: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Synthesize recent interactions and mood into an episodic dream reflection."""
        recent_events = []
        mem = getattr(self, "memory", None)
        if mem is not None and hasattr(mem, "get_recent_events"):
            try:
                recent_events = [str(e).strip() for e in (mem.get_recent_events() or []) if str(e).strip()]
            except Exception:
                recent_events = []

        mood_obj = getattr(self, "mood", None)
        mood_state = getattr(mood_obj, "state", {}) if mood_obj is not None else {}
        happiness = int(float(mood_state.get("happiness", 50) if isinstance(mood_state, dict) else 50))
        energy = int(float(mood_state.get("energy", 50) if isinstance(mood_state, dict) else 50))
        curiosity = int(float(mood_state.get("curiosity", 50) if isinstance(mood_state, dict) else 50))

        pruned_cnt = int((prune_res or {}).get("deleted", 0)) if isinstance(prune_res, dict) else 0
        cons_cnt = int((cons_res or {}).get("consolidated", 0)) if isinstance(cons_res, dict) else 0
        highlights = "; ".join(recent_events[-3:]) if recent_events else "quiet cycle with restful homeostasis"
        
        # ── LLM Episodic Reflection (Sleep Consolidation) ───────────────
        llm_reflection: Optional[str] = None
        agent_svc = getattr(self, "agent", None)
        if agent_svc is not None and recent_events:
            try:
                events_text = "\n".join(f"- {ev}" for ev in recent_events[-6:])
                prompt = (
                    "Sen SentryBOT robotunun bilişsel hafızasısın. Robot şu an gece uyku modunda "
                    "ve günün olaylarını sindiriyor (Episodic Reflection). Aşağıdaki son etkileşim "
                    "ve olayları inceleyerek kullanıcı alışkanlıkları, ilgi alanları ve robotun öğrendiği "
                    f"dersler hakkında 1-2 cümlelik kalıcı bir hafıza özeti yaz:\n\n{events_text}"
                )
                if hasattr(agent_svc, "generate_reflection"):
                    llm_reflection = agent_svc.generate_reflection(prompt)
                elif hasattr(agent_svc, "client") and hasattr(agent_svc.client, "generate_text"):
                    llm_reflection = agent_svc.client.generate_text(prompt)
            except Exception as exc:
                logger.debug("LLM dream reflection synthesis skipped: %s", exc)
                llm_reflection = None

        if llm_reflection and str(llm_reflection).strip():
            summary = (
                f"Dream reflection (LLM): {str(llm_reflection).strip()} "
                f"[homeostasis: happiness={happiness}, energy={energy}, curiosity={curiosity}]"
            )
        else:
            summary = (
                f"Dream cycle reflection: reviewed {len(recent_events)} events "
                f"(pruned={pruned_cnt}, consolidated={cons_cnt}), "
                f"homeostasis[happiness={happiness}, energy={energy}, curiosity={curiosity}]. "
                f"Highlights: {highlights}"
            )

        record: Dict[str, Any] = {
            "kind": "episode",
            "name": "dream_reflection",
            "summary": summary,
            "tags": ["dream_cycle", "reflection"],
            "events_reviewed": len(recent_events),
            "llm_synthesized": bool(llm_reflection),
        }
        self.state["last_dream_reflection"] = record

        # Persist reflection to SocialDB moments if available
        social_db = getattr(self, "social_db", None)
        if social_db is not None and hasattr(social_db, "moments"):
            try:
                owner_id = getattr(self, "owner_id", "owner") or "owner"
                social_db.moments.add_or_boost(
                    person_id=str(owner_id),
                    text=summary[:210],
                    salience=0.85,
                    kind="dream_reflection",
                )
            except Exception as exc:
                logger.debug("SocialDB dream reflection moment save skipped: %s", exc)

        wm = getattr(self, "world_memory", None)
        if wm is not None and hasattr(wm, "observe"):
            mem_lock = getattr(self, "_memory_write_lock", None)
            obs_payload = {
                "kind": "episode",
                "name": "dream_reflection",
                "summary": summary,
                "confidence": 0.85,
                "tags": ["dream_cycle", "reflection"],
            }
            try:
                if mem_lock is not None:
                    with mem_lock:
                        wm.observe(obs_payload, source="dream_cycle")
                else:
                    wm.observe(obs_payload, source="dream_cycle")
            except TypeError:
                try:
                    wm.observe(obs_payload)
                except Exception as exc2:
                    logger.debug("world_memory.observe fallback failed in dream reflection: %s", exc2)
            except Exception as exc:
                logger.debug("world_memory.observe failed in dream reflection: %s", exc)
        return record

    run_dream_reflection = _run_dream_reflection

    def _check_sleep_cycle(self) -> None:
        sleep_cfg = self.config.get("behaviors", {}).get("sleep", {})
        if not sleep_cfg.get("enabled", False):
            return

        hour = datetime.datetime.now().hour
        start = sleep_cfg.get("start_hour", 3)
        end = sleep_cfg.get("end_hour", 6)

        if start > end:
            should_sleep = hour >= start or hour < end
        else:
            should_sleep = start <= hour < end

        if should_sleep and not self.state["is_sleeping"]:
            logger.info("Going to sleep...")
            self._check_darkness_appraisal(time.time())
            self._deliver_timeline_summary()
            self.state["is_sleeping"] = True
            self.memory.add_event("Going to sleep now.")
            self.client.push_interaction_event("autonomy.sleep")
            ran = self._run_scene("sleepy_entry", context={"hour": hour})
            if not ran:
                from .vocal_prosody import resolve_autonomy_language

                is_en = resolve_autonomy_language(self).startswith("en")
                self.client.queue_action("head_move", priority=70, payload={"pan": 90, "tilt": 120})
                self._speak_with_mood("Good night." if is_en else "İyi geceler.", emotion="tired")
            self.client.set_speech_tracking(False)

        elif not should_sleep and self.state["is_sleeping"]:
            logger.info("Waking up!")
            self.state["is_sleeping"] = False
            self.memory.add_event("Waking up from sleep.")
            self.appraise_event("rested")
            if hasattr(self.mood, "satisfy_need"):
                rest_fill = float(
                    self.config.get("defaults", {})
                    .get("mood", {})
                    .get("needs", {})
                    .get("rest", {})
                    .get("sleep_fill", 35)
                )
                self.mood.satisfy_need("rest", rest_fill)
            self.mood.modify("energy", 100)
            self.client.push_interaction_event("autonomy.wake")
            if not self._run_scene("wake_entry", context={"hour": hour}):
                from .vocal_prosody import resolve_autonomy_language

                is_en = resolve_autonomy_language(self).startswith("en")
                self._speak_with_mood("Good morning." if is_en else "Günaydın.", emotion="joy")
            self.client.set_speech_tracking(True)
