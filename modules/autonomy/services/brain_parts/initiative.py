"""Own initiative: what the robot would like to do unasked, and the doing of whatever the centre picks.

Nothing else in the brain speaks, looks or moves by its own decision. A part that notices something
offers a Wish; `_decide_what_to_do` lets the DecisionCenter choose one, and this file carries it out.
"""
from __future__ import annotations

from collections import deque
from functools import partial
import logging
import math
import time
from typing import Any, Deque, Dict, List, Tuple

from modules.common.failure_log import note_failure

from ..brain_lanes import offload
from ..companion_goal_selector import without_action_types
from ..decision_center import DecisionCenter, Situation, Wish
from ..needs_engine import normalize_unit_score
from ..reaction_learner import QuietWords, ReactionLearner
from .vocal_prosody import resolve_autonomy_language

logger = logging.getLogger("autonomy.initiative")


def _fade(age_s: float, span_s: float) -> float:
    """1 when it just happened, 0 once `span_s` has passed."""
    return max(0.0, min(1.0, 1.0 - age_s / span_s)) if span_s > 0 else 0.0


class InitiativeMixin:
    """Gathers wishes, asks the decision centre and carries out its choice."""

    config: Dict[str, Any]
    state: Dict[str, Any]

    def _init_initiative(self) -> None:
        cfg = self.config.get("decision_center")
        self._initiative_cfg: Dict[str, Any] = cfg if isinstance(cfg, dict) else {}
        self.reactions = ReactionLearner(self._initiative_cfg.get("learning"))
        self.decisions = DecisionCenter(self._initiative_cfg, learned=self.reactions.weight)
        self.quiet_words = QuietWords(self._initiative_cfg.get("quiet"))
        self._awake_since = time.time()
        self._greeted_at: Dict[str, float] = {}
        self._warned_at: Dict[str, float] = {}
        self._person_emotions: Dict[str, str] = {}
        self._own_lines: Deque[Tuple[float, str]] = deque(maxlen=20)

    def _initiative_number(self, key: str, default: float) -> float:
        return float(self._initiative_cfg.get(key, default))

    # -- deciding ----------------------------------------------------------------
    def _decide_what_to_do(self, now: float) -> None:
        here = self._somebody_here(now)
        situation = self._situation(now, here)
        self.reactions.watch(now, still_here=here)
        if self.reactions.changed:
            offload(self, "chores", self.reactions.save, key="reactions")
        if not situation.talking and self._goal_is_under_way():
            offload(self, "deeds", self._maybe_tick_companion_life_loop, now, key="companion_goal")
        wish = self.decisions.decide(self._wishes(now, here), situation, now)
        if wish is not None and not offload(self, wish.lane, self._carry_out, wish, key=f"deed:{wish.kind}"):
            self.decisions.finished(wish, said=False)

    def _carry_out(self, wish: Wish) -> None:
        said = False
        try:
            said = wish.act() is True
        except Exception as exc:
            note_failure(f"deed {wish.kind}", exc, logger)
        finally:
            self.decisions.finished(wish, said=said)
        if said or not self.decisions.speaks(wish.kind):
            for need, amount in self.decisions.eases(wish.kind).items():
                self.mood.satisfy_need(need, amount)

    def _situation(self, now: float, here: bool) -> Situation:
        talking = self._conversation_active()
        if talking:
            self.state["last_talk_at"] = now
        last_talk = max(float(self.state.get(key, 0.0) or 0.0) for key in ("last_talk_at", "last_speech_time"))
        return Situation(somebody_here=here, talking=talking, quiet=self._wants_quiet(now), last_talk_at=last_talk)

    def _conversation_active(self) -> bool:
        if self._person_is_talking():
            return True
        if getattr(self, "_agentic_decision_in_progress", False):
            return False
        return self._robot_is_speaking() or bool(getattr(getattr(self, "agent", None), "is_busy", False))

    def _somebody_here(self, now: float) -> bool:
        return self._who_is_here(now) != []

    def _who_is_here(self, now: float) -> List[str]:
        """Names of the people in view, the one seen last first."""
        window = self._initiative_number("here_for_s", 30.0)
        seen = [(at, name) for name, at in dict(self._people_in_view_at).items() if now - at <= window]
        return [name for _at, name in sorted(seen, reverse=True)]

    def _wants_quiet(self, now: float) -> bool:
        if now < float(self.state.get("quiet_until", 0.0) or 0.0) or self.client.is_quiet_time():
            return True
        needs = self.state.get("companion_needs")
        needs = needs if isinstance(needs, dict) else {}
        return bool((needs.get("preferences") or {}).get("quiet_mode") or (needs.get("routines") or {}).get("quiet_time"))

    # -- wishes ------------------------------------------------------------------
    def _wishes(self, now: float, here: bool) -> List[Wish]:
        lonely = self._wishes_with_company(now) if here else self._wishes_when_alone(now)
        return [*self._battery_wish(), *lonely, *self._goal_wish(), *self._idea_wish(), *self._pastime_wish()]

    def _wishes_with_company(self, now: float) -> List[Wish]:
        wishes = [Wish("attend", self._look_at_person, topic=self._who_is_here(now)[0], need=0.5, lane="body")]
        if self._owner_report_pending and self._attempt_log and self._owner_seen_recently():
            wishes.append(Wish("report", self._tell_owner_about_attempts, need=1.0, lane="words"))
        proactive = self._companion_block("proactive")
        if proactive.get("enabled", True) and (self._owner_seen_recently() or not proactive.get("owner_only", False)):
            needs = self.mood.get_needs()
            wishes.append(Wish("chat", partial(self._say_something, now), need=needs["social"] / 100.0, lane="words"))
            wishes.extend(self._remark_wish(now, float(proactive.get("scene_comment_min_importance", 0.45))))
        return wishes

    def _remark_wish(self, now: float, min_importance: float) -> List[Wish]:
        importance = float(self.state.get("scene_importance", 0.0) or 0.0)
        summary = str(self.state.get("scene_summary", "") or "")
        if not self.state.get("scene_unspoken") or importance < min_importance or len(summary) < 6:
            return []
        fresh = _fade(now - float(self.state.get("scene_changed_at", 0.0) or 0.0), self._initiative_number("scene_fades_s", 240.0))
        act = partial(self._say_something, now, about_scene=True)
        return [Wish("remark", act, topic=summary[:60], need=importance * fresh, novelty=fresh, lane="words")]

    def _wishes_when_alone(self, now: float) -> List[Wish]:
        if not self.owner_cfg.get("enabled") or self._has_full_owner_authority():
            return []
        missing_s = now - max(float(self.state.get("owner_last_seen", 0.0) or 0.0), self._awake_since)
        return [Wish("scan", self._look_for_owner, need=_fade(missing_s, self._initiative_number("owner_hope_s", 900.0)), lane="body")]

    def _goal_wish(self) -> List[Wish]:
        """The goal the needs came up with. It is carried out without its ready-made lines."""
        plan = self.state.get("companion_goal")
        if not isinstance(plan, dict) or plan.get("deferred") or not plan.get("auto_execute"):
            return []
        intent = str(plan.get("intent") or plan.get("behavior") or "")
        if not intent or intent in (self._initiative_cfg.get("covered_goals") or []):
            return []
        need = normalize_unit_score((plan.get("scores") or {}).get(str(plan.get("dominant_need") or "")))
        act = partial(self.tick_companion_auto_execute, {"goal_plan": without_action_types(plan, {"speech"})})
        return [Wish("goal", act, topic=intent, need=need, lane="deeds")]

    def _goal_is_under_way(self) -> bool:
        store = getattr(self, "goal_store", None)
        return store is not None and store.active_or_waiting() is not None

    def _idea_wish(self) -> List[Wish]:
        """Let the language model think about the situation; off unless `agentic.enabled`."""
        if not self._needs_an_idea():
            return []
        needs = self.mood.get_needs()
        need = max(needs["social"], needs["stimulation"]) / 100.0
        return [Wish("idea", partial(self._submit_agentic_decision, "boredom"), need=need, lane="thoughts")]

    def _pastime_wish(self) -> List[Wish]:
        names = [str(name) for name in self._initiative_cfg.get("pastimes") or []]
        if not names:
            return []
        done = {deed.topic: deed.at for deed in self.decisions.recent(50) if deed.kind == "pastime"}
        name = min(names, key=lambda n: done.get(n, 0.0))
        need = self.mood.get_needs()["stimulation"] / 100.0
        return [Wish("pastime", partial(self._pass_the_time, name), topic=name, need=need, lane="body")]

    # -- wishes raised by something that happened ----------------------------------
    def _notice_arrival(self, name: str, result: Dict[str, Any], now: float) -> None:
        self._person_emotions.pop(name, None)
        act = partial(self._greet_person, name, dict(result), now)
        self.decisions.offer(Wish("greet", act, topic=name, need=1.0, lane="words"), now)
        self.wake()

    def _notice_emotion(self, name: str, emotion: str, now: float) -> None:
        """A face changed; what stays the same is not worth a word."""
        before, self._person_emotions[name] = self._person_emotions.get(name), emotion
        if emotion == before:
            return
        if emotion == "joy" and before is not None:
            self.reactions.smiled(now)
        act = partial(self._mirror_person_emotion, {"name": name, "emotion": emotion})
        if self._is_mirrored(emotion):
            need = 0.3 if emotion == "joy" else 1.0
            self.decisions.offer(Wish("empathy", act, topic=emotion, need=need, novelty=1.0, lane="words"), now)

    def _notice_hazards(self, hazards: Any, now: float) -> None:
        """Warn about a danger once. The camera words it differently each time, so compare word by word."""
        names = sorted({self._hazard_name(h) for h in hazards or []} - {""})
        self.state["scene_hazards"] = names
        rule_s = self.decisions.repeat_after_s("hazard")
        known = [self._scene_tokens(name) for name, at in self._warned_at.items() if now - at < rule_s]
        fresh = [name for name in names if not any(self._scene_tokens(name) & tokens for tokens in known)]
        if fresh:
            act = partial(self._warn, fresh)
            self.decisions.offer(Wish("hazard", act, topic=", ".join(fresh), need=1.0, novelty=1.0, lane="words"), now)
            self.wake()

    @staticmethod
    def _hazard_name(hazard: Any) -> str:
        """ "knife 0.8m" and {"label": "knife"} are both a knife."""
        if isinstance(hazard, dict):
            hazard = hazard.get("label") or hazard.get("name") or hazard.get("type") or hazard.get("description")
        words = [word for word in str(hazard or "").split() if not word[:1].isdigit()]
        return " ".join(words)[:80].strip(" ,.")

    def _note_answer(self, text: str) -> None:
        if self.quiet_words.meaning(text) != "quiet":
            self.reactions.answered(time.time())

    def _handle_quiet_request(self, text: str, lang: str) -> bool:
        """ "Sus" and "konuşabilirsin" are for the robot itself, not questions for the language model."""
        meaning, now = self.quiet_words.meaning(text), time.time()
        if meaning == "quiet":
            self.state["quiet_until"] = now + float((self._initiative_cfg.get("quiet") or {}).get("for_s", 1800))
            self.reactions.silenced(now)
            self._barge_in_stop_speaking()
            self.client.push_interaction_event("companion.quiet")
            offload(self, "body", self._emit_idle_visuals, "blink", key="quiet")  # a nod without a sound
            return True
        if meaning == "talk" and now < float(self.state.get("quiet_until", 0.0) or 0.0):
            self.state["quiet_until"] = 0.0
            self._speak_with_mood("Okay, I'm here." if lang.startswith("en") else "Tamam, buradayım.", emotion="joy", language=lang)
            return True
        return False

    # -- deeds: each returns True when the robot said something ----------------------
    def _look_at_person(self) -> None:
        self._focus_on_target({"label": "person"})

    def _pass_the_time(self, name: str) -> None:
        self._trigger_animation(name)

    def _say_something(self, asked_at: float, about_scene: bool = False) -> bool:
        """Small talk, or a remark about what the camera just saw."""
        speaker = next((name for name in self._who_is_here(asked_at) if name != "Unknown"), "")
        scene = {key: self.state.get(f"scene_{key}") for key in ("summary", "importance", "unspoken")} if about_scene else {}
        plan = self.proactive_planner.propose(
            dominant_emotion=str(self.mood.get_dominant_emotion() or "neutral"),
            last_speaker=speaker,
            owner_present=self._owner_seen_recently(),
            social_profile=self.relationship_memory.social_profile(speaker) if speaker else {},
            scene=scene,
            needs=self.mood.get_needs(),
            language=resolve_autonomy_language(self),
            already_said=self._said_lately(asked_at),
            body={"battery_low": bool(self._battery_stage), "cpu_temp_c": self.state.get("cpu_temp_c")},
        )
        if about_scene:
            self.state["scene_unspoken"] = False
        return self._say_unasked("remark" if about_scene else "chat", plan or {}, asked_at)

    def _greet_person(self, name: str, result: Dict[str, Any], seen_at: float) -> bool:
        """Welcome somebody: always with the body, with words only when it has been a while."""
        owner, unknown = self._is_owner_name(name), name == "Unknown"
        if owner:
            self._light_up_for_owner()
        greeting = self._initiative_cfg.get("greeting") or {}
        aloud = seen_at - self._greeted_at.get(name, 0.0) >= float(greeting.get("again_after_s", 1800))
        if unknown and not self._vision_cfg.get("speak_on_unknown", False):
            aloud = False
        plan = self._greeting_plan(name, result) if aloud and not self._wants_quiet(seen_at) else {}
        scene = self._pick_vision_scene(name, result)
        if plan and self._say_unasked("greet", plan, seen_at, scene=scene, context={"name": name}):
            self._greeted_at[name] = seen_at
            return True
        if not self._conversation_started_since(seen_at):
            self._run_scene(scene, context={"name": name, "greeting": ""})
        return False

    def _greeting_plan(self, name: str, result: Dict[str, Any]) -> Dict[str, Any]:
        if self._is_owner_name(name) and self.companion_rituals.enabled:
            lang = resolve_autonomy_language(self)
            return self.companion_rituals.greeting(
                line_generator=self.companion_lines,
                speaker=self._address_owner("affectionate"),
                plain=str(self.owner_cfg.get("greeting_en" if lang.startswith("en") else "greeting") or ""),
                needs=self.mood.get_needs(),
                dominant_emotion=str(self.mood.get_dominant_emotion() or "neutral"),
                absence_s=self._absence_of_owner(result),
                already_said=self._said_lately(time.time()),
                language=lang,
            )
        line = self._compose_greeting_for_person(name, result)
        return {"text": line or "", "emotion": "curiosity" if name == "Unknown" else "joy", "event": "companion.greeting"}

    def _absence_of_owner(self, result: Dict[str, Any]) -> float:
        away_s = float(result.get("away_s") or 0.0)
        return away_s if math.isfinite(away_s) else self._owner_absence_seconds(time.time())

    def _said_lately(self, now: float) -> List[str]:
        """Its own lines of the last hours: a companion that repeats itself is a machine."""
        span_s = self._initiative_number("no_repeat_s", 7200.0)
        return [text for at, text in self._own_lines if now - at < span_s]

    def _warn(self, hazards: List[str]) -> bool:
        now = time.time()
        self._warned_at = {name: at for name, at in self._warned_at.items() if now - at < 3600.0}
        self._warned_at.update({name: now for name in hazards})
        self.appraise_event("visual_hazard", intensity=min(1.0, len(hazards) / 2.0))
        if self._robot_is_speaking():
            self._barge_in_stop_speaking()
        is_en = resolve_autonomy_language(self).startswith("en")
        turkish = {} if is_en else self.decisions.cfg.get("hazard_names_tr") or {}
        what = ", ".join(turkish.get(name.lower(), name) for name in hazards)
        self._say(f"Careful! I can see: {what}." if is_en else f"Dikkat! Şunu görüyorum: {what}.", "fear")
        return True

    def _say(self, text: str, emotion: str) -> None:
        self._speak_with_mood(text, emotion=emotion, language=resolve_autonomy_language(self))
        self._remember_own_words(text)

    def _say_unasked(
        self, kind: str, plan: Dict[str, Any], asked_at: float, *, scene: str = "", context: Dict[str, Any] | None = None
    ) -> bool:
        """Say a line nobody asked for, unless the moment has passed while it was being thought up."""
        text, emotion = str(plan.get("text") or "").strip(), str(plan.get("emotion") or "neutral")
        now = time.time()
        too_late = now - asked_at > float((self._initiative_cfg.get("greeting") or {}).get("max_delay_s", 10))
        if not text or too_late or self._wants_quiet(now) or self._conversation_started_since(asked_at):
            return False
        if kind != "greet" and text in self._said_lately(now):
            return False
        self._own_lines.append((now, text))
        self.client.push_interaction_event(str(plan.get("event") or f"companion.{kind}"), {"text": text, "emotion": emotion})
        if scene and self._run_scene(scene, context={**(context or {}), "greeting": text, "emotion": emotion}):
            self._remember_own_words(text)
        else:
            self._say(text, emotion)
        self.reactions.said(kind, now, smiling="joy" in self._person_emotions.values())
        self.memory.add_event(f"Said unasked ({kind}): {text}")
        return True

    def _remember_own_words(self, text: str) -> None:
        """An answer to what the robot said itself only makes sense when the language model knows it said it."""
        remember = getattr(getattr(self, "agent", None), "remember_own_words", None)
        if callable(remember):
            remember(text)

    def _conversation_started_since(self, asked_at: float) -> bool:
        """A line the robot thought up is out of place once somebody has started to talk."""
        return self._person_is_talking() or float(self.state.get("last_speech_time", 0) or 0) > asked_at

    def _companion_block(self, name: str) -> Dict[str, Any]:
        companion = self.config.get("companion")
        block = companion.get(name) if isinstance(companion, dict) else None
        return block if isinstance(block, dict) else {}


__all__ = ["InitiativeMixin"]
