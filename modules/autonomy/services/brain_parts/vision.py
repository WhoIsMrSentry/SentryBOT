"""Vision sensing and reactions for AutonomyBrain."""
from __future__ import annotations

import logging
import random
import time
from typing import Any, Dict

from modules.common.failure_log import note_failure

from .animations import head_pose

logger = logging.getLogger("autonomy.vision")


class VisionMixin:
    """Handles periodic vision polling and reactions."""

    def _sense_vision(self) -> None:
        if not self._vision_cfg.get("enabled", False):
            return
        now = time.time()
        regular = now - self.state.get("last_vision_poll", 0.0) >= self._vision_cfg.get("poll_interval_s", 3)
        if regular:
            self.state["last_vision_poll"] = now
            self._take_in_scene()
        if regular or now < float(self.state.get("look_closely_until", 0.0) or 0.0):
            self._take_in_people(now)

    def _take_in_scene(self) -> None:
        """Look at the whole picture: what changed, who is there, is anything dangerous?"""
        try:
            ctx_resp = self._get_cached_visual_context()
            if not (ctx_resp and ctx_resp.get("available")):
                return
            ctx, now = ctx_resp.get("context") or {}, time.time()
            importance = float(ctx.get("importance_score", 0.0) or 0.0)
            changed = self._track_scene_context(ctx, importance)
            if changed and importance > 0.6 and self.state.get("is_bored"):
                self.state["is_bored"] = False
                self.memory.add_event("Saw something important, no longer bored.")
            people = [p for p in ctx.get("people") or [] if isinstance(p, dict)]
            for person in people:
                self._sense_emotion(person, now)
            self._place_people(people)
            self._notice_hazards(ctx.get("hazards"), now)
            self._feed_needs_with_sight(ctx, people, now, changed)
        except Exception as exc:
            note_failure("taking in the scene", exc, logger)

    def _take_in_people(self, now: float) -> None:
        max_results = self._vision_cfg.get("max_results", 5)
        results = self.client.get_latest_vision_results(limit=max_results)
        if not results:
            return
        ignored = {label.lower() for label in self._vision_cfg.get("ignore_labels", [])}
        # Sort vision results by priority: owner > family > friend > familiar > known > unknown
        sorted_results = sorted(results, key=self._person_priority_rank, reverse=True)
        for res in sorted_results:
            label = (res.get("label") or "").lower()
            if label in ignored:
                continue
            self._handle_vision_result(res)
        decay_window = max(10, self.owner_cfg.get("speaker_window_s", 10))
        self._current_people = {
            name: ts for name, ts in self._current_people.items() if now - ts <= decay_window
        }

    def _person_priority_rank(self, result: Dict[str, Any]) -> int:
        name = str(result.get("name") or result.get("label") or "")
        if self._is_owner_name(name):
            return 100
        rec_level = result.get("recognition_level")
        if isinstance(rec_level, (int, float)):
            return int(rec_level) * 15
        rel = str(result.get("relationship") or "").lower()
        rel_scores = {
            "owner": 90,
            "family": 75,
            "friend": 60,
            "familiar": 45,
            "known": 30,
            "stranger": 10,
            "unknown": 5,
        }
        if rel in rel_scores:
            return rel_scores[rel]
        if name and name.lower() not in {"unknown", "person"}:
            return 25
        return 0

    _sense_visual_tracking = _sense_vision

    @staticmethod
    def _scene_tokens(summary: str) -> set:
        return {t for t in str(summary or "").lower().split() if len(t) > 2}

    def _track_scene_context(self, ctx_data: Dict[str, Any], importance: float) -> bool:
        """Remember the current surroundings; True when they changed in a meaningful way."""
        summary = str(ctx_data.get("summary", "") or "").strip()
        if not summary:
            return False
        prev = str(self.state.get("last_scene_summary", "") or "")
        prev_tokens = self._scene_tokens(prev)
        cur_tokens = self._scene_tokens(summary)
        novelty = 1.0
        if prev_tokens:
            union = prev_tokens | cur_tokens
            novelty = (len(prev_tokens ^ cur_tokens) / len(union)) if union else 0.0

        self.state["scene_summary"] = summary
        self.state["scene_importance"] = importance

        threshold = float(self._vision_cfg.get("scene_novelty_threshold", 0.5))
        changed = novelty >= threshold and summary != prev
        if changed:
            self.state["last_scene_summary"] = summary
            self.state["scene_changed_at"] = time.time()
            self.state["scene_unspoken"] = True
            try:
                self.client.push_interaction_event(
                    "environment.scene_changed",
                    {"summary": summary[:160], "importance": round(importance, 2)},
                )
            except Exception:
                pass
            if hasattr(self, "appraise_event"):
                self.appraise_event("scene_change", intensity=min(1.0, novelty))
            if importance >= 0.5:
                self.mood.modify("curiosity", 6)
        return changed

    def _empathy_cfg(self) -> Dict[str, Any]:
        cfg = self._vision_cfg.get("empathy")
        return cfg if isinstance(cfg, dict) else {}

    @staticmethod
    def _canonical_emotion(raw: Any) -> str:
        name = str(raw or "").strip().lower()
        try:
            from modules.common.emotion_vocab import get_vocab

            canon = get_vocab().canonical(name) if name else ""
            return str(getattr(canon, "value", canon))
        except Exception:
            return name

    def _is_mirrored(self, emotion: str) -> bool:
        cfg = self._empathy_cfg()
        allowed = {str(x).strip().lower() for x in (cfg.get("mirror") or ["joy", "sadness", "fear"])}
        return bool(cfg.get("enabled", True)) and emotion in allowed

    def _sense_emotion(self, person: Dict[str, Any], now: float) -> None:
        emotion = self._canonical_emotion(person.get("emotion"))
        if emotion:
            self._notice_emotion(str(person.get("name") or "Unknown"), emotion, now)

    def _mirror_person_emotion(self, result: Dict[str, Any]) -> bool:
        """Show that the robot noticed how somebody feels; True when it also said so."""
        emotion = self._canonical_emotion(result.get("emotion"))
        if not self._is_mirrored(emotion):
            return False
        self.state["last_emotion"] = emotion
        self.express(emotion)
        self.client.push_interaction_event(f"vision.person_emotion_{emotion}")
        if self._empathy_cfg().get("speak_on_mirror", False):
            from .vocal_prosody import resolve_autonomy_language

            is_en = resolve_autonomy_language(self).startswith("en")
            replies = (
                {
                    "joy": "You look happy, that makes me happy too.",
                    "sadness": "You look sad. Are you okay?",
                    "fear": "Did something scare you?",
                    "worried": "You look worried.",
                }
                if is_en
                else {
                    "joy": "Mutlu görünüyorsun, ben de mutlu oldum.",
                    "sadness": "Üzgün görünüyorsun. İyi misin?",
                    "fear": "Bir şey mi korkuttu seni?",
                    "worried": "Endişeli görünüyorsun.",
                }
            )
            plan = {"text": replies.get(emotion, ""), "emotion": emotion}
            return self._say_unasked("empathy", plan, time.time())
        return False

    def _handle_vision_result(self, result: Dict[str, Any]) -> None:
        now, person = time.time(), self._is_person(result)
        name = (person and result.get("name")) or result.get("label") or result.get("name")
        if not name:
            return
        arrived = False
        if person:
            away_s = self._note_in_view(name, now)
            self._people_distance[name] = result.get("distance_m")
            arrived = away_s >= float(self._vision_cfg.get("greet_absence_s", 300)) and not self._is_a_known_face_turned_away(name, now)
            self._sense_emotion(result, now)
            if arrived:
                self._welcome(name, {**result, "away_s": away_s}, now)
        cooldown = self._compute_person_cooldown(result)
        if now - self._people_last_seen.get(name, 0.0) < cooldown and not arrived:
            return
        self._people_last_seen[name] = now
        self._remember_sighting(name, result, person)

    @staticmethod
    def _is_person(result: Dict[str, Any]) -> bool:
        """The camera reports people and things alike; a cup has no name, or is called "Unknown"."""
        return (
            str(result.get("label") or "").lower() in {"person", "face", "human"}
            or str(result.get("name") or "Unknown") != "Unknown"
        )

    def _is_a_known_face_turned_away(self, name: str, now: float) -> bool:
        """Somebody the robot knows becomes "Unknown" for a moment when they look aside."""
        window = 2.0 * float(self._vision_cfg.get("poll_interval_s", 5)) + 5.0
        return name == "Unknown" and any(
            other != "Unknown" and now - at <= window for other, at in dict(self._people_in_view_at).items()
        )

    def _welcome(self, name: str, result: Dict[str, Any], now: float) -> None:
        """Somebody came (back): be glad or careful, and wish to greet them."""
        logger.info("Vision >>> %s geldi.", name)
        self.state["last_interaction"] = now
        self.client.push_interaction_event("vision.person", {"name": name})
        relationship = "owner" if self._is_owner_name(name) else self._relationship_of(name)
        if relationship == "owner":
            self.appraise_event("owner_returned")
        elif relationship in {"enemy", "stranger", "threat"}:
            self.mood.modify("fear", 15)
            self.mood.modify("anger", 10)
        else:
            self.appraise_event("new_person" if name == "Unknown" else "greeted")
        self._notice_arrival(name, result, now)

    def _relationship_of(self, name: str) -> str:
        if name == "Unknown":
            return ""
        try:
            record = (self._get_cached_person_memory(name) or {}).get("record") or {}
            return str(record.get("relationship") or "").lower()
        except Exception as exc:
            logger.debug("Looking up %s failed: %s", name, exc)
            return ""

    def _remember_sighting(self, name: str, result: Dict[str, Any], person: bool) -> None:
        self.memory.add_event(f"Vision {name} tespit etti.")
        self.world_memory.observe(
            {
                "kind": "person" if person and name != "Unknown" else "object",
                "name": name,
                "confidence": result.get("confidence", 1.0),
                "emotion": result.get("emotion", ""),
                "distance_m": result.get("distance_m", 0.0),
            },
            source="vision",
        )
        if person and name != "Unknown":
            self._track_person_stat(name)
            self._note_person_seen(name, emotion=str(result.get("emotion", "") or ""))

    def _note_in_view(self, name: str, now: float) -> float:
        """Remember that `name` is in view; returns for how many seconds they were not (inf: never seen yet)."""
        away_s = now - self._people_in_view_at.get(name, float("-inf"))
        self._current_people[name] = self._people_in_view_at[name] = now
        if self._is_owner_name(name):
            self._note_owner_in_view(now)
        return away_s

    def _compose_greeting_for_person(self, name: str, result: Dict[str, Any]) -> str | None:
        summary = None
        try:
            record = (
                self._get_cached_person_memory(name)
                if hasattr(self, "_get_cached_person_memory")
                else self.client.get_person_memory(name)
            )
            if record:
                summary = ((record.get("record") or {}).get("last_summary") or {}).get("text")
        except Exception:
            summary = None
        from .vocal_prosody import resolve_autonomy_language

        target_lang = resolve_autonomy_language(self)
        is_en = target_lang.startswith("en")
        distance = result.get("distance_m")
        prefer_llm = self._vision_cfg.get("prefer_llm_greetings", False)
        if prefer_llm and self.config.get("llm", {}).get("enabled", False):
            if is_en:
                prompt = (
                    "Generate a short, warm greeting.\n"
                    f"Name: {name}\n"
                    f"Distance: {distance if distance else 'unknown'}\n"
                    f"Summary: {summary or 'no special notes'}\n"
                    f"Happiness: {int(self.mood['happiness'])}/100, Energy: {int(self.mood['energy'])}/100.\n"
                    "Keep it under 10 words, speak ONLY in English."
                )
            else:
                prompt = (
                    "Kisa ve sicak bir selamlama uret.\n"
                    f"İsim: {name}\n"
                    f"Mesafe: {distance if distance else 'bilinmiyor'}\n"
                    f"Özet: {summary or 'özel bilgi yok'}\n"
                    f"Mutluluk: {int(self.mood['happiness'])}/100, Enerji: {int(self.mood['energy'])}/100.\n"
                    "10 kelimeyi geçme, Türkçe konuş."
                )
            try:
                resp = self.client.chat_line(prompt, language=target_lang)
                if resp and resp.get("answer"):
                    return resp["answer"].strip()
            except Exception:
                pass
        if is_en:
            pieces = [f"Hello {name}"]
            conf = result.get("confidence")
            if isinstance(conf, (int, float)) and float(conf) < 0.5 and name != "Unknown":
                pieces = [f"Hello, this might be {name}"]
            if distance:
                try:
                    pieces.append(f"you are about {float(distance):.1f} meters away.")
                except Exception:
                    pass
        else:
            pieces = [f"Merhaba {name}"]
            conf = result.get("confidence")
            if isinstance(conf, (int, float)) and float(conf) < 0.5 and name != "Unknown":
                pieces = [f"Merhaba, bu kişi {name} olabilir"]
            if distance:
                try:
                    pieces.append(f"yaklaşık {float(distance):.1f} metre uzaklıktasın.")
                except Exception:
                    pass
        if summary:
            pieces.append(summary[:120])
        return " ".join(pieces)

    def _focus_on_target(self, result: Dict[str, Any]) -> None:
        if self._trigger_animation("vision_focus"):
            return
        self.client.push_interaction_event("vision.focus", {"label": result.get("label")})
        cfg = self._vision_cfg.get("focus", {}) if isinstance(self._vision_cfg.get("focus", {}), dict) else {}
        min_j = int(cfg.get("jitter_min", -3))
        max_j = int(cfg.get("jitter_max", 3))
        deadband = int(cfg.get("deadband_deg", 2))
        smooth = float(cfg.get("smoothing", 0.55))

        current, tilt = head_pose(self)
        jitter = random.randint(min_j, max_j)
        proposed = max(0, min(180, current + jitter))
        if abs(proposed - current) < max(0, deadband):
            return

        target = int(round((current * smooth) + (proposed * (1.0 - smooth))))
        self.state["current_pan"] = target
        self.client.queue_action(
            "head_move", priority=60, payload={"pan": target, "tilt": tilt}
        )
        self._blink_fallback()

    def _compute_person_cooldown(self, result: Dict[str, Any]) -> float:
        base = float(self._vision_cfg.get("person_cooldown_s", 25))
        dyn = (
            self._vision_cfg.get("dynamic_cooldown", {})
            if isinstance(self._vision_cfg.get("dynamic_cooldown", {}), dict)
            else {}
        )
        if not bool(dyn.get("enabled", False)):
            return base
        near_dist = float(dyn.get("near_distance_m", 1.2))
        far_dist = float(dyn.get("far_distance_m", 3.0))
        near_mul = float(dyn.get("near_multiplier", 0.6))
        far_mul = float(dyn.get("far_multiplier", 1.3))
        dist = result.get("distance_m")
        if not isinstance(dist, (int, float)):
            return base
        if dist <= near_dist:
            return max(2.0, base * near_mul)
        if dist >= far_dist:
            return max(2.0, base * far_mul)
        return base

    def _pick_vision_scene(self, name: str, result: Dict[str, Any]) -> str:
        if self._is_owner_name(name):
            return "owner_return"
        dist = result.get("distance_m")
        if name == "Unknown":
            if isinstance(dist, (int, float)) and dist <= 1.2:
                return "vision_greeting_unknown_close"
            return "vision_greeting_unknown"
        if isinstance(dist, (int, float)) and dist <= 1.2:
            return "vision_greeting_known_close"
        return "vision_greeting_known"
