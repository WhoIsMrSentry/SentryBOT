"""Speech and tone helpers for AutonomyBrain."""
from __future__ import annotations

import logging
import time
import uuid

try:
    from modules.voice.speak.services.lang_detect import detect_text_language
except ImportError:
    detect_text_language = None

from .vocal_prosody import VocalProsodyMixin

logger = logging.getLogger("autonomy.vocal")


class VocalMixin(VocalProsodyMixin):
    """Adds speaking helpers, social context recall, and speech reaction handling."""

    def _handle_barge_in_and_wakeword(self, text: str, low: str, has_wake: bool, request_id: str) -> bool:
        from modules.voice.speech.services.wake_phrase import (
            contains_wakeword,
            is_wakeword_echo_transcript,
        )

        robot_speaking = self._robot_is_speaking()
        urgent = False
        s1_engine = getattr(self, "system1_engine", None)
        if robot_speaking and s1_engine is not None and (
            getattr(s1_engine, "is_available", False) or getattr(s1_engine, "_is_available", False)
        ):
            try:
                decision = s1_engine.decide(text)
                urgent = bool(decision and s1_engine.is_emergency_decision(decision))
            except Exception as exc:
                logger.debug("System 1 urgency check for barge-in failed: %s", exc)

        if self.barge_in.should_interrupt(
            robot_speaking=robot_speaking,
            user_text=text,
            has_wakeword=has_wake,
            urgent=urgent,
        ):
            self._barge_in_stop_speaking()
        elif has_wake:
            self._barge_in_stop_speaking()

        if contains_wakeword(low) and is_wakeword_echo_transcript(text, recent_wakeword=False):
            self._run_scene("wakeword_reaction", context={"text": text})
            logger.info("Wakeword-only utterance; listening for command.")
            try:
                self.client.start_speech_listening()
            except Exception:
                pass
            with self._speech_req_lock:
                if self._active_speech_req_id == request_id:
                    self._speech_busy = False
            return True
        return False

    def _handle_persona_command(self, text: str, lang: str, request_id: str) -> bool:
        try:
            from modules.common.persona_scope import set_active_persona
            from modules.ai_provider.services.persona_rag import PersonaManager
        except Exception:
            return False

        agent = getattr(self, "agent", None)
        mgr = getattr(agent, "persona_manager", None) if agent is not None else None
        if mgr is None:
            try:
                mgr = PersonaManager()
                personas = mgr.list_personas()
            except Exception:
                personas = []
            finally:
                try:
                    mgr.close()  # type: ignore[union-attr]
                except Exception:
                    pass
        else:
            personas = mgr.list_personas()

        parsed = self._parse_persona_voice_command(text, personas=personas)
        if parsed is None:
            return False
        target_pid, req_lang = parsed

        meta: dict = {}
        try:
            if agent is not None and hasattr(agent, "apply_persona"):
                state = agent.apply_persona(target_pid, response_language=req_lang, trigger_emotion=True)
                meta = dict(state.get("meta") or {})
            else:
                local_mgr = PersonaManager()
                try:
                    loaded = local_mgr.load_persona(target_pid)
                    meta = dict(loaded.get("manifest") or {})
                    if req_lang:
                        meta["response_language"] = req_lang
                    set_active_persona(target_pid, meta=meta)
                finally:
                    local_mgr.close()
        except Exception as exc:
            logger.debug("Persona voice switch failed for '%s': %s", target_pid, exc)
            return False

        eff_lang = req_lang or str(meta.get("response_language") or "")
        speak_lang = eff_lang if eff_lang in {"tr", "en"} else str(lang or "tr")
        greeting = str(meta.get("greeting_en" if speak_lang == "en" else "greeting_tr") or "").strip()
        if not greeting:
            greeting = f"{meta.get('display_name', target_pid)} mode active." if speak_lang == "en" else f"{meta.get('display_name', target_pid)} modu aktif."
        voice_hint = str(meta.get("tts_voice_en") if speak_lang == "en" else meta.get("tts_voice") or "").strip() or None
        default_em = str(meta.get("default_emotion") or "neutral").strip().lower()
        self.state["active_persona"] = target_pid
        if eff_lang in {"tr", "en"}:
            self.state["last_speech_language"] = eff_lang
        self.state["last_interaction"] = time.time()
        try:
            self.client.push_interaction_event("persona.switched", {"persona": target_pid, "language": speak_lang})
        except Exception:
            pass
        self._speak_with_mood(greeting, emotion=default_em, language=speak_lang, voice=voice_hint)
        logger.info("Persona switched via voice command -> %s (lang=%s, voice=%s)", target_pid, speak_lang, voice_hint)
        return True

    def _handle_speech_command_shortcuts(self, text: str, lang: str, request_id: str) -> bool:
        if self._handle_persona_command(text, lang, request_id):
            with self._speech_req_lock:
                if self._active_speech_req_id == request_id:
                    self._speech_busy = False
            return True
        companion_cfg = self.config.get("companion", {}) if isinstance(self.config.get("companion"), dict) else {}
        if companion_cfg.get("emotion_command_shortcut", True):
            if self._handle_emotion_command(text, lang):
                with self._speech_req_lock:
                    if self._active_speech_req_id == request_id:
                        self._speech_busy = False
                return True
        if companion_cfg.get("voice_ai_tools", True) and getattr(self, "agent", None):
            return False
        return False

    def _process_speech_social_context(self, text: str, voice_speaker: str | None = None) -> str | None:
        self.mood.modify("happiness", 5)
        sentiment_event = self._sentiment_event_for_text(text)
        if sentiment_event:
            self.appraise_event(sentiment_event)
        self.memory.add_event(f"User said: {text}")
        self._log_conversation(text)
        vs = str(voice_speaker or "").strip()
        if vs and vs.lower() != "unknown":
            speaker = vs                       # voice identity outranks a stale camera window
        else:
            speaker = self._guess_active_person()
        if speaker:
            self.state["last_speaker"] = speaker
            self._note_person_seen(speaker, emotion=str(self.state.get("last_emotion") or ""))
            self._remember_person_chat(speaker, text, role="user")
            if sentiment_event:
                self._apply_interaction_feedback(sentiment_event, speaker, text)
        self._maybe_emit_speech_excited(text, sentiment_event)
        return speaker

    def _handle_blocked_or_special_commands(self, text: str, speaker: str | None, lang: str) -> bool:
        eff_lang = self._resolve_autonomy_language(lang) if hasattr(self, "_resolve_autonomy_language") else lang
        blocked_response = self._maybe_block_request(text, language=eff_lang)
        if blocked_response:
            message, emotion = blocked_response
            self._speak_with_mood(message, emotion=emotion, language=eff_lang)
            return True
        if self._features_locked_for_request(text, language=eff_lang):
            return True
        if self._handle_follow_commands(text, speaker, eff_lang):
            return True
        return False

    def _handle_offline_mode(self, text: str, lang: str) -> bool:
        offline_cfg = self.config.get("offline_mode", {})
        if not bool(offline_cfg.get("enabled", False)):
            return False
        target_service = "ollama"
        if not self.client.is_service_available(target_service):
            eff_lang = self._resolve_autonomy_language(lang) if hasattr(self, "_resolve_autonomy_language") else lang
            fallback = self._offline_reply(text, target_service, language=eff_lang)
            self.client.push_interaction_event("autonomy.offline", {"service": target_service})
            self._speak_with_mood(fallback, emotion="neutral", language=eff_lang)
            self.memory.add_event(f"Offline fallback reply used for {target_service}: {fallback}")
            return True
        return False

    def _try_agent_core_path(self, text: str, lang: str, speaker: str | None, request_id: str) -> bool:
        """Hand one user turn to agent_core. Autonomy remains the planner if this returns False."""
        if not getattr(self, "agent", None):
            return False
        try:
            if not self.agent.speech_arbiter._speak_fn:
                self.agent.speech_arbiter.set_speak_fn(
                    lambda text, tone=None, language=None, trace_id=None, voice=None: self.client.speak_preferred(
                        text,
                        tone=tone,
                        language=language or lang,
                        trace_id=trace_id,
                        voice=voice or (
                            self.agent.effective_tts_voice(language or lang)
                            if hasattr(self.agent, "effective_tts_voice")
                            else None
                        ),
                    )
                )
            enriched_text = self._enrich_user_text_with_companion_context(text=text, speaker=speaker)
            t0 = time.monotonic()
            agent_result = self.agent.step(
                enriched_text,
                language=lang,
                speaker=speaker,
                native_tools=True,
                trace_id=request_id,
            )
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
            if isinstance(getattr(self, "state", None), dict):
                self.state["agent_last_latency_ms"] = elapsed_ms
            if isinstance(agent_result, dict) and agent_result.get("cancelled"):
                return True
            if agent_result is None:
                logger.info("Agent Core busy or turn preempted; skipping duplicate Ollama fallback.")
                return True
            if not self._is_active_request(request_id):
                return True
            if isinstance(agent_result, dict) and agent_result.get("ok", True) is not False and (
                agent_result.get("text")
                or agent_result.get("speech_handled")
                or agent_result.get("actions")
            ):
                if not self._is_active_request(request_id):
                    return True
                self.state["last_interaction"] = time.time()
                reply_text = str(agent_result.get("text") or "").strip()
                if reply_text and hasattr(self, "apply_llm_response"):
                    try:
                        reply_text = str(self.apply_llm_response(reply_text, None, reply_text, speak=False) or "").strip()
                    except Exception:
                        pass
                if reply_text:
                    final_lang = lang
                    if detect_text_language:
                        final_lang = detect_text_language(reply_text, default=lang)
                    logger.info("🤖 SentryBOT Reply [%s]: %s", final_lang, reply_text)
                    print(f"\n========================================\n🤖 [SentryBOT ({final_lang})]:\n{reply_text}\n========================================\n", flush=True)
                    self.memory.add_event(f"Agent replied: {reply_text}")
                    self._remember_person_chat(speaker, reply_text, role="assistant")
                    if not agent_result.get("speech_handled"):
                        tone = self._tone_profile(self.state.get("last_emotion") or self.mood.get_dominant_emotion())
                        voice_fn = getattr(self.agent, "effective_tts_voice", None)
                        voice_hint = voice_fn(final_lang) if callable(voice_fn) else None
                        extra_kw = {"voice": voice_hint} if voice_hint else {}
                        self.agent.speech_arbiter.enqueue_final(
                            reply_text,
                            language=final_lang,
                            tone=tone,
                            trace_id=request_id,
                            **extra_kw,
                        )
                    return True
                if agent_result.get("speech_handled"):
                    return True
                logger.warning(
                    "Agent Core returned actions without spoken reply (%d actions); falling back to direct LLM.",
                    len(agent_result.get("actions") or []),
                )
                return False
        except Exception as exc:
            logger.warning("Agent Core step failed, falling back to direct LLM: %s", exc)
        return False

    def _try_direct_llm_path(self, text: str, lang: str, speaker: str | None, request_id: str) -> None:
        logger.info("Routing to Ollama...")
        enriched_text = self._enrich_user_text_with_companion_context(text=text, speaker=speaker)
        resp = self.client.chat(enriched_text, source_lang=lang, response_lang=lang)
        response_text = ""
        response_actions = None
        raw_response = None
        if resp and "answer" in resp:
            response_text = resp["answer"]
            response_actions = resp.get("actions")
            raw_response = resp.get("raw")
            trans = resp.get("translation") if isinstance(resp, dict) else None
            if isinstance(trans, dict) and trans.get("response_lang"):
                lang = str(trans.get("response_lang"))

        if not response_text:
            return
        if not self._is_active_request(request_id):
            return
        clean_text = self.apply_llm_response(response_text, response_actions, raw_response, speak=False)
        if not clean_text:
            logger.info("LLM response only triggered physical actions.")
            return
        if not self._is_active_request(request_id):
            return
        self.state["last_interaction"] = time.time()
        self._remember_person_chat(speaker, clean_text, role="assistant")
        final_lang = lang
        if detect_text_language:
            final_lang = detect_text_language(clean_text, default=lang)
        logger.info("🤖 SentryBOT Reply [%s]: %s", final_lang, clean_text)
        print(f"\n========================================\n🤖 [SentryBOT ({final_lang})]:\n{clean_text}\n========================================\n", flush=True)
        self._speak_with_mood(clean_text, language=final_lang)
        self.memory.add_event(f"I replied: {clean_text}")

    def _react_to_speech(self, text: str, source_lang: str | None = None, voice_speaker: str | None = None) -> None:
        from modules.voice.speech.services.wake_phrase import contains_wakeword, strip_wakeword_prefix

        low = str(text or "").lower()
        has_wake = contains_wakeword(low)

        request_id = uuid.uuid4().hex[:10]
        with self._speech_req_lock:
            self._active_speech_req_id = request_id
            self._speech_busy = True

        logger.info("Heard: %s", text)
        self.state["last_interaction"] = time.time()
        lang = str(source_lang or self.state.get("last_speech_language") or "tr")

        if self._handle_barge_in_and_wakeword(text, low, has_wake, request_id):
            return

        if has_wake:
            stripped_cmd = strip_wakeword_prefix(text, include_phonetic=False)
            if stripped_cmd and stripped_cmd != text:
                text = stripped_cmd
                if detect_text_language:
                    lang = detect_text_language(text, default=lang or "tr") or lang

        agent_obj = getattr(self, "agent", None)
        if (
            agent_obj is not None
            and getattr(agent_obj, "is_busy", False)
            and callable(getattr(agent_obj, "cancel_active_turn", None))
        ):
            try:
                agent_obj.cancel_active_turn(reason="superseded_by_new_speech", interrupt_speech=True)
            except Exception:
                pass

        if self._handle_speech_command_shortcuts(text, lang, request_id):
            return

        speaker = self._process_speech_social_context(text, voice_speaker=voice_speaker)

        if self._handle_blocked_or_special_commands(text, speaker, lang):
            return

        if self._handle_offline_mode(text, lang):
            return

        try:
            if self._try_agent_core_path(text, lang, speaker, request_id):
                return
            self._try_direct_llm_path(text, lang, speaker, request_id)
        except Exception as exc:
            logger.error("Failed to generate reply: %s", exc)
            self.appraise_event("command_failed", emit=False)
            self.client.push_interaction_event("error", {"source": "ollama", "reason": "chat_failed"})
            self._apply_emotion_visual_state("fear")
        finally:
            with self._speech_req_lock:
                if self._active_speech_req_id == request_id:
                    self._speech_busy = False

    def _is_active_request(self, request_id: str) -> bool:
        with self._speech_req_lock:
            return self._active_speech_req_id == request_id

    def _apply_interaction_feedback(self, event: str, speaker: str, text: str) -> None:
        try:
            self.feedback_learner.apply(event, speaker, text=text)
        except Exception:
            pass

    def _remember_person_chat(self, speaker: str | None, text: str, role: str) -> None:
        person = str(speaker or "").strip()
        if not person or person.lower() == "unknown" or not text:
            return
        try:
            self.relationship_memory.add_chat(name=person, role=role, text=text)
        except Exception:
            pass
        try:
            self.client.append_person_chat(person=person, text=text, role=role)
        except Exception:
            pass

    def _enrich_user_text_with_companion_context(self, text: str, speaker: str | None) -> str:
        raw = str(text or "").strip()
        spk = str(speaker or "").strip()
        if not raw or not spk:
            return raw
        profile = self.relationship_memory.social_profile(spk)
        if not profile:
            return raw
        likes = profile.get("likes", []) if isinstance(profile.get("likes", []), list) else []
        topics = profile.get("topics", []) if isinstance(profile.get("topics", []), list) else []
        top_memory = str(profile.get("top_memory", "")).strip()
        hints = []
        trust = float(profile.get("trust_score", 0.0) or 0.0)
        if trust >= 0.7:
            hints.append("trust=high")
        elif trust <= 0.3:
            hints.append("trust=low")
        if likes:
            hints.append(f"likes={','.join([str(x) for x in likes[:3]])}")
        if topics:
            hints.append(f"topics={','.join([str(x) for x in topics[:3]])}")
        recalled = ""
        try:
            from modules.autonomy.services.recall import most_relevant

            candidates = self.relationship_memory.recall_candidates(spk)
            recalled = most_relevant(raw, candidates) or ""
        except Exception:
            recalled = ""
        if recalled:
            hints.append(f"recall={recalled[:90]}")
        elif top_memory:
            hints.append(f"memory={top_memory[:90]}")
        if not hints:
            return raw
        enriched = f"{raw}\n\n[CompanionContext speaker={spk}] {', '.join(hints)}"
        logger.info("Companion context injected | speaker=%s hints=%s", spk, ", ".join(hints))
        try:
            self.client.push_interaction_event("companion.context_injected", {"speaker": spk})
        except Exception:
            pass
        return enriched

    def _note_person_seen(self, name: str, emotion: str = "") -> None:
        person = str(name or "").strip()
        if not person or person.lower() == "unknown":
            return
        try:
            self.relationship_memory.observe_person(
                name=person,
                is_owner=bool(self._is_owner_name(person)) if hasattr(self, "_is_owner_name") else False,
                emotion=emotion,
            )
        except Exception:
            pass

    def _handle_follow_commands(self, text: str, speaker: str | None, language: str) -> bool:
        low = str(text or "").lower()
        eff_lang = self._resolve_autonomy_language(language) if hasattr(self, "_resolve_autonomy_language") else (language or "tr")
        is_en = str(eff_lang).strip().lower().startswith("en")
        stop_tokens = [
            "takibi bırak",
            "takibi birak",
            "beni takip etmeyi bırak",
            "beni takip etmeyi birak",
            "takipten çık",
            "takipten cik",
            "takibi durdur",
            "stop following",
            "stop tracking",
            "unfollow me",
        ]
        start_tokens = [
            "beni takip et",
            "beni izle",
            "yüzümü takip et",
            "yuzumu takip et",
            "follow me",
            "track me",
            "follow my face",
        ]

        if any(token in low for token in stop_tokens):
            result = self.client.stop_face_follow()
            ok = bool(isinstance(result, dict) and result.get("ok", False))
            if is_en:
                message = "I stopped face tracking." if ok else "I can't stop face tracking right now."
            else:
                message = "Yüz takibini durdurdum." if ok else "Yüz takibini şu an durduramıyorum."
            self._speak_with_mood(message, emotion="neutral", language=eff_lang)
            self.memory.add_event("Face follow stopped by voice command.")
            return True

        if any(token in low for token in start_tokens):
            target = None
            if speaker and str(speaker).strip() and str(speaker).strip().lower() != "unknown":
                target = str(speaker).strip()
            elif self.state.get("last_speaker") and str(self.state.get("last_speaker")).lower() != "unknown":
                target = str(self.state.get("last_speaker")).strip()

            result = self.client.start_face_follow(person=target)
            ok = bool(isinstance(result, dict) and result.get("ok", False))
            if ok:
                if is_en:
                    message = (
                        f"Okay {target}, face tracking is on."
                        if target
                        else "Face tracking is enabled; I'll follow once I lock onto you."
                    )
                elif target:
                    message = f"Tamam {target}, yüzünden takip modunu açtım."
                else:
                    message = "Yüz takibini açtım, seni kilitleyince takip edeceğim."
                self.memory.add_event(f"Face follow started. target={target or 'auto'}")
                self._speak_with_mood(message, emotion="joy", language=eff_lang)
            else:
                fail_msg = "I can't start face tracking right now." if is_en else "Yüz takibini şu an başlatamıyorum."
                self._speak_with_mood(fail_msg, emotion="neutral", language=eff_lang)
            return True

        return False
