from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, Optional

logger = logging.getLogger("autonomy.scenario_rituals")


class ScenarioRitualsMixin:
    """Proactive behaviors, companion rituals, auto-execution ticking, and scenario replays."""

    state: Dict[str, Any]
    config: Dict[str, Any]
    mood: Any
    client: Any
    memory: Any
    proactive_planner: Any
    companion_rituals: Any
    companion_lines: Any
    goal_selector: Any
    goal_auto_execute_gate: Any
    execute_companion_goal: Any

    def _record_companion_outcome(
        self, plan: dict | None, result: dict | None, *, now: float | None = None
    ) -> dict:
        """Record a bounded, selector-consumable summary of the most recent companion action."""
        cfg = self.config.get("outcome_learning", {}) if isinstance(getattr(self, "config", {}), dict) else {}
        cfg = cfg if isinstance(cfg, dict) else {}
        if not bool(cfg.get("enabled", False)):
            return {"ok": False, "available": False, "reason": "outcome_learning_disabled"}
        action_plan = plan if isinstance(plan, dict) else {}
        execution = result if isinstance(result, dict) else {}
        timestamp = float(now if now is not None else time.time())
        lifecycle = execution.get("lifecycle", {}) if isinstance(execution.get("lifecycle"), dict) else {}
        state = str(lifecycle.get("state") or "")
        succeeded = bool(execution.get("ok")) and state not in {"blocked", "failed", "cancelled"}
        delta = float(
            cfg.get("success_weight_adjustment", 0.0) if succeeded else cfg.get("failure_weight_adjustment", 0.0)
        )
        intent = str(
            action_plan.get("intent")
            or (action_plan.get("goal_formation") or {}).get("selected_intent")
            or action_plan.get("behavior")
            or ""
        ).strip()
        dominant = str(action_plan.get("dominant_need") or "").strip()
        adjustments = {}
        if intent:
            adjustments[intent] = delta
        if dominant and dominant != intent:
            adjustments[dominant] = delta
        outcome = {
            "timestamp": timestamp,
            "plan_id": action_plan.get("plan_id"),
            "intent": intent or None,
            "behavior": action_plan.get("behavior"),
            "succeeded": succeeded,
            "lifecycle_state": state,
            "reason": execution.get("reason"),
            "candidate_weight_adjustments": adjustments,
            "temporary_avoid_tags": list(cfg.get("failure_avoid_tags", [])) if not succeeded else [],
        }
        self.state["companion_outcome"] = outcome
        # Feed intent-keyed outcome into formation evaluator when available.
        formation = getattr(self, "goal_formation", None) or getattr(getattr(self, "goal_selector", None), "goal_formation", None)
        if formation is not None and intent and hasattr(formation, "evaluator"):
            try:
                formation.evaluator.record_outcome(intent, succeeded=succeeded, now=timestamp)
                formation._last_ingested_outcome_ts = timestamp
            except Exception:
                pass
        return {"ok": True, "available": True, "outcome": outcome}

    def run_companion_e2e_scenario(self, payload: Optional[dict] = None) -> dict:
        """Replay ordered companion decision inputs without commanding hardware."""
        data = payload if isinstance(payload, dict) else {}
        timeline = data.get("timeline") or data.get("steps") or []
        timeline = timeline if isinstance(timeline, list) else []
        results = []
        all_passed = True
        for index, raw_step in enumerate(timeline):
            step = raw_step if isinstance(raw_step, dict) else {}
            snapshot = dict(step.get("needs_snapshot") or step.get("needs") or {})
            for field in (
                "perception",
                "audio",
                "memory",
                "capability_health",
                "outcome_learning",
                "reflection_policy",
            ):
                value = step.get(field)
                if isinstance(value, dict):
                    snapshot[field] = dict(value)
            owner_present = bool(step.get("owner_present", False))
            timestamp = float(step.get("timestamp", index))
            plan = self.goal_selector.select(snapshot, owner_present=owner_present, now=timestamp)
            expected = step.get("expected") if isinstance(step.get("expected"), dict) else {}
            checks = {}
            expected_map = {
                "recommended_goal": plan.get("recommended_goal"),
                "behavior": plan.get("behavior"),
                "semantic": plan.get("pet_expression_hint"),
                "suppressed": bool(plan.get("suppressed") or not plan.get("auto_execute", True)),
            }
            for field, actual in expected_map.items():
                if field in expected:
                    checks[field] = {"expected": expected[field], "actual": actual, "passed": expected[field] == actual}
            explanation_fragment = str(expected.get("explanation_contains") or "")
            if explanation_fragment:
                explanation = str(plan.get("decision_explanation") or "")
                checks["explanation_contains"] = {
                    "expected": explanation_fragment,
                    "actual": explanation,
                    "passed": explanation_fragment in explanation,
                }
            passed = all(item.get("passed", False) for item in checks.values()) if checks else True
            all_passed = all_passed and passed
            results.append({
                "index": index,
                "timestamp": timestamp,
                "plan": plan,
                "checks": checks,
                "passed": passed,
            })
        outcome = {
            "ok": all_passed,
            "available": True,
            "replay": True,
            "step_count": len(results),
            "passed_count": sum(1 for item in results if item["passed"]),
            "steps": results,
        }
        self.state["companion_e2e_scenario"] = outcome
        return outcome

    def get_companion_auto_execute_snapshot(self) -> dict:
        try:
            current = self.state.get("companion_auto_execute")
            if isinstance(current, dict) and current:
                return dict(current)
            if hasattr(self, "goal_auto_execute_gate"):
                status = self.goal_auto_execute_gate.status()
                status["available"] = False
                status["reason"] = "never_checked"
                return status
        except Exception as exc:
            return {"ok": False, "available": False, "error": str(exc)}
        return {"ok": False, "available": False, "reason": "auto_execute_gate_missing"}

    def tick_companion_auto_execute(self, payload: Optional[dict] = None, force: bool = False, **_: object) -> dict:
        try:
            body = payload if isinstance(payload, dict) else {}
            resumed = False
            previous_status = None
            plan = body.get("goal_plan") if isinstance(body.get("goal_plan"), dict) else None

            # Batch 4: always resume a valid ACTIVE/WAITING goal before new need selection.
            persist_cfg = {}
            executor_cfg = self.config.get("companion_goal_executor", {}) if isinstance(self.config, dict) else {}
            if isinstance(executor_cfg, dict) and isinstance(executor_cfg.get("goal_persistence"), dict):
                persist_cfg = executor_cfg.get("goal_persistence") or {}
            resume_on_tick = bool(persist_cfg.get("resume_on_tick", True))
            store = getattr(self, "goal_store", None)
            if resume_on_tick and store is not None and not isinstance(plan, dict):
                store.expire_due_goals()
                snap = store.active_or_waiting()
                if snap is not None and isinstance(snap.goal_plan, dict):
                    plan = dict(snap.goal_plan)
                    previous_status = snap.status.value if hasattr(snap.status, "value") else str(snap.status)
                    resumed = True
                    traces = getattr(getattr(self, "agent", None), "decision_traces", None)
                    if traces is None and hasattr(self, "goal_executor"):
                        traces = getattr(self.goal_executor, "decision_traces", None)
                    if traces is not None and hasattr(traces, "record"):
                        traces.record(
                            goal_id=snap.goal_id,
                            decision="goal_resume",
                            reason="resume_active_or_waiting_before_need_select",
                            next_action="execute",
                            metadata={
                                "previous_status": previous_status,
                                "new_status": "active",
                                "goal_id": snap.goal_id,
                            },
                        )
                    try:
                        from modules.agent_core.services.runtime.schemas import GoalStatus

                        store.mark_status(snap.goal_id, GoalStatus.ACTIVE)
                    except Exception:
                        pass

            if not isinstance(plan, dict):
                plan = self.get_companion_goal_snapshot() if hasattr(self, "get_companion_goal_snapshot") else {}

            # Batch 5: deferred formation decisions must not execute.
            if isinstance(plan, dict) and (plan.get("deferred") or plan.get("formation_disposition") == "defer"):
                result = {
                    "ok": True,
                    "should_execute": False,
                    "executed": False,
                    "deferred": True,
                    "reason": str(plan.get("reason") or "goal_deferred"),
                    "resumed_goal": resumed,
                }
                self.state["companion_auto_execute"] = result
                return result

            decision = self.goal_auto_execute_gate.decide(
                plan,
                force=force,
                bypass_cooldown=bool(resumed),
            )
            if not decision.get("should_execute"):
                decision = dict(decision)
                decision["resumed_goal"] = resumed
                if resumed:
                    decision["resumed_goal_id"] = str((plan.get("typed_goal") or {}).get("id") or plan.get("plan_id") or "")
                self.state["companion_auto_execute"] = decision
                return decision
            execution = self.execute_companion_goal(
                {
                    "goal_plan": plan,
                    "dry_run": decision.get("dry_run"),
                }
            )
            result = self.goal_auto_execute_gate.mark_execution(decision, execution)
            result = dict(result) if isinstance(result, dict) else {"ok": False}
            result["resumed_goal"] = resumed
            if resumed:
                result["resumed_goal_id"] = str(
                    ((execution.get("cognitive_loop") or {}).get("goal") or {}).get("id")
                    or (plan.get("typed_goal") or {}).get("id")
                    or ""
                )
                result["previous_status"] = previous_status
            self.state["companion_auto_execute"] = result

            if plan.get("behavior") == "llm_generated_action" and hasattr(self, "reflection_planner"):
                needs = self.get_needs_snapshot() if hasattr(self, "get_needs_snapshot") else {}
                vision = self.state.get("vision_context_needs", {}).get("summary", "no context")

                def _reflect_and_store():
                    # C4: perform slow LLM synthesis outside _memory_write_lock so
                    # dream-cycle pruning/consolidation is never blocked by network I/O;
                    # only hold _memory_write_lock for the storage write itself.
                    try:
                        reflection_mem = self.reflection_planner.reflect(plan, result, needs, vision)
                        if not (reflection_mem and hasattr(self, "observe_world_memory")):
                            return
                        lock = getattr(self, "_memory_write_lock", None)
                        if lock is not None:
                            with lock:
                                self.observe_world_memory(reflection_mem, source="reflection_planner")
                        else:
                            self.observe_world_memory(reflection_mem, source="reflection_planner")
                    except Exception as e:
                        logger.error(f"Reflection failed: {e}")

                executor = getattr(self, "_worker_executor", None)
                if executor is not None:
                    try:
                        executor.submit(_reflect_and_store)
                    except Exception:
                        threading.Thread(target=_reflect_and_store, daemon=True).start()
                else:
                    threading.Thread(target=_reflect_and_store, daemon=True).start()

            return result
        except Exception as exc:
            return {"ok": False, "available": False, "should_execute": False, "executed": False, "error": str(exc)}

    def _run_companion_rituals(self, now: float) -> None:
        if getattr(self, "_speech_busy", False):
            return
        from .vocal_prosody import resolve_autonomy_language

        lang = resolve_autonomy_language(self)
        owner_present = bool(self._owner_seen_recently()) if hasattr(self, "_owner_seen_recently") else False
        plan = self.companion_rituals.propose(
            now_ts=now,
            owner_present=owner_present,
            is_sleeping=bool(self.state.get("is_sleeping", False)),
            line_generator=self.companion_lines,
            needs=self.mood.get_needs() if hasattr(self.mood, "get_needs") else {},
            dominant_emotion=str(self.mood.get_dominant_emotion() or "neutral"),
            absence_s=max(0.0, self._owner_absence_seconds(now)),
            language=lang,
        )
        if not plan:
            return
        text = str(plan.get("text", "")).strip()
        if not text:
            return
        emotion = str(plan.get("emotion", "joy")).strip()
        event = str(plan.get("event", "companion.ritual")).strip()
        try:
            self.client.push_interaction_event(event, {"text": text, "emotion": emotion})
        except TypeError:
            self.client.push_interaction_event(event)
        self._speak_with_mood(text, emotion=emotion, language=lang)
        self.memory.add_event(f"Companion ritual: {text}")
        logger.info("Companion ritual fired | event=%s emotion=%s text=%s", event, emotion, text)

    def _run_companion_proactive(self, now: float) -> None:
        if self.state.get("is_sleeping"):
            return
        if getattr(self, "_speech_busy", False):
            return
        from .vocal_prosody import resolve_autonomy_language

        lang = resolve_autonomy_language(self)
        idle_s = max(0.0, now - float(self.state.get("last_interaction", now)))
        dominant = str(self.mood.get_dominant_emotion() or "neutral")
        speaker = str(self.state.get("last_speaker") or "")
        owner_present = bool(self._owner_seen_recently()) if hasattr(self, "_owner_seen_recently") else False
        social_profile = self.relationship_memory.social_profile(speaker) if speaker else {}
        scene_ctx = {
            "summary": str(self.state.get("scene_summary", "") or ""),
            "importance": float(self.state.get("scene_importance", 0.0) or 0.0),
            "unspoken": bool(self.state.get("scene_unspoken", False)),
        }
        plan = self.proactive_planner.propose(
            now_ts=now,
            idle_s=idle_s,
            dominant_emotion=dominant,
            last_speaker=speaker,
            owner_present=owner_present,
            social_profile=social_profile,
            scene=scene_ctx,
            needs=self.mood.get_needs() if hasattr(self.mood, "get_needs") else {},
            language=lang,
        )
        if not plan:
            return
        text = str(plan.get("text", "")).strip()
        if not text:
            return
        if plan.get("scene_consumed"):
            self.state["scene_unspoken"] = False
        emotion = str(plan.get("emotion", "curiosity")).strip()
        event = str(plan.get("event", "companion.proactive")).strip()
        try:
            self.client.push_interaction_event(event, {"text": text, "emotion": emotion})
        except TypeError:
            self.client.push_interaction_event(event)
        self._speak_with_mood(text, emotion=emotion, language=lang)
        self.memory.add_event(f"Proactive companion line: {text}")
        logger.info("Companion proactive fired | event=%s emotion=%s text=%s", event, emotion, text)
