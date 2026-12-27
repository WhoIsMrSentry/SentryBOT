from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple

from modules.agent_core.services.worth_recalling import subject_words
from modules.cognitive_memory.services.text_utils import shared_words
from modules.cognitive_memory.services.world_memory_rag import told_on

if TYPE_CHECKING:
    pass

logger = logging.getLogger("agent.tools.social")

_MOST_NOTES = 8
_MOST_FOUND = 14
_MOST_SAID = 3
_LOOK_OUTSIDE = (
    "(If this does not answer the question and it is about something public, such as a person's work, a book or a place, "
    "call web_search now; do not offer to do it.)"
)


def _get_world_rag() -> Any:
    try:
        from modules.cognitive_memory.services.world_memory_rag import get_default as _get_default_wm

        return _get_default_wm()
    except Exception:
        return None


def _least_score(rag: Any) -> float:
    return float((getattr(rag, "cfg", None) or {}).get("recall_min_score", 0.5))


def _notes_about(about: str) -> List[Dict[str, Any]]:
    """What the robot was told and noticed about this. Every note about a person counts, not only the best one."""
    rag = _get_world_rag()
    if rag is None:
        return []
    try:
        found = rag.recall(about, limit=_MOST_NOTES).get("items") or []
        least = _least_score(rag) if about else 0.0
        return [item for item in found if float(item.get("rank_score", 0.0)) >= least]
    except Exception as exc:
        logger.debug("the notes could not be read: %s", exc)
        return []


def _note_line(item: Dict[str, Any]) -> str:
    day = told_on(item)
    return f"[{item.get('kind', 'fact')}:{item.get('name', '')}{f', told {day}' if day else ''}] {item.get('summary', '')}"


def _format_expression_summary(
    canon: str,
    intensity: float,
    dur: float,
    mods: List[str],
    render: Any,
) -> str:
    neo = render.get("neopixel", {}) if isinstance(render, dict) and isinstance(render.get("neopixel"), dict) else {}
    oled = render.get("oled", {}) if isinstance(render, dict) and isinstance(render.get("oled"), dict) else {}
    voice = render.get("voice", {}) if isinstance(render, dict) and isinstance(render.get("voice"), dict) else {}
    return (
        f"Expressed {canon} (intensity={intensity:.2f}, "
        f"{dur:.1f}s) across {', '.join(mods)}. "
        f"Render: LED={neo.get('effect', 'n/a')} "
        f"RGB={neo.get('rgb', 'n/a')}, "
        f"OLED={oled.get('animation', 'n/a')}, "
        f"TTS={voice.get('tone', 'n/a')}"
    )


def _said_about(about: str, lines: List[str]) -> List[str]:
    """The lines of this talk that share the most words with the question; the newest ones when there are many."""
    counted = [(shared_words(about, line), line) for line in lines]
    most = max((count for count, _ in counted), default=0)
    return [line for count, line in counted if most and count == most][-_MOST_SAID:]


class SocialToolsMixin:
    """Social and Interaction tools for ToolRegistry."""

    heard: str = ""  # the sentence that is being answered
    said_in_this_talk: Optional[Callable[[], List[str]]] = None

    def _localize_speech(self, text: str, language: str = "", default_lang: str = "") -> Tuple[str, str]:
        cleaned = str(text or "").strip()
        out_lang = str(language or "").strip().lower()
        loc_fn = getattr(self, "localize_speech_fn", None)
        if cleaned and callable(loc_fn):
            try:
                cleaned, out_lang = loc_fn(cleaned, out_lang)
            except Exception:
                pass
        if not out_lang and default_lang:
            out_lang = default_lang
        return cleaned, out_lang

    def speak(self, text: str, tone: str = "", language: str = "", voice: str = "") -> str:
        cleaned = str(text or "").strip()
        if not cleaned:
            return "Error: nothing to speak."
        cleaned, out_lang = self._localize_speech(cleaned, language)
        payload: Dict[str, Any] = {"text": cleaned}
        if tone:
            payload["tone"] = str(tone).strip().lower()
        if out_lang:
            payload["language"] = out_lang
        if voice:
            payload["voice"] = str(voice).strip()
        result = self.queue_action("speak", priority=60, ttl_ms=10000, payload=payload)
        if result.startswith("Action queued"):
            return f"Speaking: {cleaned[:80]}"
        return result

    def oled_face(self, expression: str) -> str:
        if not self.client:
            return "Error: Hardware client disconnected."
        key = str(expression or "").strip().lower()
        pip_activities = {
            "listening",
            "thinking",
            "scanning",
            "searching",
            "working",
            "processing",
            "connecting",
            "sleep",
            "alert",
        }
        legacy_anims = {"scan", "emotive", "blink", "wink", "all", "icons"}
        if key in pip_activities or key in legacy_anims:
            resp = self.client.oled_anim(key)
        else:
            resp = self.client.oled_show(key)
        return f"OLED face updated to {expression}. Response: {resp}"

    def set_emotion(self, emotion: str) -> str:
        """Compatibility wrapper: route emotion changes through Expression service."""
        return self.express_emotion(
            emotion=emotion,
            intensity=1.0,
            duration_s=3.0,
            modalities=["leds", "oled", "head"],
            text=None,
            language="",
        )

    def express_emotion(
        self,
        emotion: str,
        intensity: float = 1.0,
        duration_s: float = 3.0,
        modalities: list[str] | None = None,
        text: str | None = None,
        language: str = "",
    ) -> str:
        """Express an emotion across all modalities through shared arbiters and Expression service."""
        if not self.client:
            return "Error: Hardware client disconnected."
        try:
            intensity_val = min(2.0, max(0.1, float(intensity)))
            dur = min(30.0, max(0.5, float(duration_s)))
            mods = list(modalities) if modalities else ["leds", "oled", "voice", "head"]
            try:
                from modules.common.emotion_vocab import get_vocab

                render = get_vocab().get_render_dict(emotion)
                canon = render["canonical"] if isinstance(render, dict) else str(emotion).strip().lower()
            except Exception:
                render = None
                canon = str(emotion).strip().lower()

            expr_arbiter = getattr(self, "expression_arbiter", None)
            if expr_arbiter is not None and "leds" in mods and hasattr(expr_arbiter, "claim_lights"):
                if not expr_arbiter.claim_lights(
                    "agent_core",
                    force=False,
                    priority=60,
                    ttl_s=dur + 0.3,
                ):
                    return "Expression skipped: lights_locked"

            spoken_text, out_lang = self._localize_speech(str(text or ""), language, default_lang="tr")

            payload = {
                "emotion": canon,
                "intensity": round(intensity_val, 3),
                "duration_s": round(float(dur), 3),
                "modalities": mods,
                "text": spoken_text,
                "language": out_lang,
            }
            arbiter = getattr(self, "action_arbiter", None)
            if arbiter is not None:
                from modules.agent_core.services.action_arbiter import ActionRequest

                decision = arbiter.submit(
                    ActionRequest(
                        type="express",
                        source="agent_core",
                        priority=60,
                        ttl_ms=int(dur * 1000) + 1000,
                        payload=payload,
                    )
                )
                if not decision.get("ok"):
                    return f"Expression skipped: {decision.get('reason', 'arbiter_denied')}"
                if isinstance(decision.get("result"), dict):
                    res_data = decision["result"].get("data") or decision["result"]
                    if not res_data.get("ok", True):
                        return f"Expression skipped: {res_data.get('reason', 'unknown')}"
                    return _format_expression_summary(canon, intensity_val, dur, mods, render)

            try:
                resp = self._http.post("/expression/express", json_data=payload, timeout=3.0)
                if resp.status_code == 200:
                    body = resp.json()
                    ok = body.get("ok", False)
                    if not ok:
                        return f"Expression skipped: {body.get('reason', 'unknown')}"
                    return _format_expression_summary(canon, intensity_val, dur, mods, render)
                return f"Expression failed: HTTP {resp.status_code}"
            except Exception as exc:
                return f"Expression failed: {exc}"
        except (TypeError, ValueError) as exc:
            return f"Expression parameter error: {exc}"

    def interaction_event(self, event: str) -> str:
        if not self.client:
            return "Error: Hardware client disconnected."
        self.client.push_interaction_event(event)
        return f"The lights and eyes show {event}; the body does not move with this."

    def search_memory(self, query: str) -> str:
        q = str(query or "").strip()
        if not q:
            return "No matching memories found."
        about = " ".join(subject_words(q))  # empty: "what do you have in your memory", then everything counts
        results = [f"[said in this talk] {line}" for line in self._said_before(q)]
        notes = _notes_about(about)
        results.extend(map(_note_line, notes))
        known = tuple(str(note["summary"]) for note in notes if note.get("summary"))

        # 2. Episodic memory
        if getattr(self, "memory", None) is not None and hasattr(self.memory, "search_memory"):
            try:
                episodic = self.memory.search_memory(q, limit=5) or []
                for item in episodic:
                    if not isinstance(item, dict):
                        results.append(str(item))
                    elif not (known and str(item.get("content", "")).endswith(known)):  # else it stands above already
                        results.append(f"[episodic:{item.get('type', 'log')}] {item.get('content', '')}")
            except Exception:
                pass

        # 3. ChatRAG (semantic long-term dialogue chunks with ONNX E5 rerank)
        try:
            from modules.cognitive_memory.services.chat_rag import get_default as _get_chat_rag

            rag = _get_chat_rag()
            for item in rag.recall(about, limit=4):
                if not about or float(item.get("score", 0.0)) >= _least_score(rag):
                    results.append(f"[chat_rag:{item.get('role', 'chat')}] {item.get('text', '')}")
        except Exception:
            pass

        if not results:
            return f"No matching memories found. {_LOOK_OUTSIDE}"
        return "\n".join([*results[:_MOST_FOUND], _LOOK_OUTSIDE])

    def _said_before(self, query: str) -> List[str]:
        """A small model searches here for what stands a few lines above; "Hocamın adı neydi" in its own words is
        "hocanın adı", so the sentence that was heard counts too."""
        lines = self.said_in_this_talk() if self.said_in_this_talk else []
        about = " ".join(subject_words(f"{query} {self.heard}"))
        asked = " ".join(self.heard.split())
        return _said_about(about, [line for line in lines if not (asked and asked.startswith(line))])

    def remember_fact(self, fact: str, category: str = "observation", subject: str = "") -> str:
        """Save a durable fact, preference, or object location into long-term & semantic RAG memory."""
        cleaned_fact = str(fact or "").strip()
        if not cleaned_fact:
            return "Error: empty fact."
        cat = str(category or "observation").strip().lower() or "observation"
        subj = str(subject or cleaned_fact[:32]).strip() or cat
        saved_to: List[str] = []

        if getattr(self, "memory", None) is not None and hasattr(self.memory, "remember"):
            try:
                self.memory.remember("fact", f"[{cat}:{subj}] {cleaned_fact}", importance=8)
                saved_to.append("episodic")
            except Exception:
                pass

        wm = _get_world_rag()
        if wm is not None:
            try:
                res = wm.observe(
                    {
                        "kind": cat,
                        "name": subj,
                        "summary": cleaned_fact,
                        "told": True,
                        "confidence": 0.90,
                        "salience": 0.85,
                    },
                    source="agent_tool",
                )
                if isinstance(res, dict) and res.get("ok"):
                    saved_to.append("world_memory_rag")
            except Exception:
                pass

        if cat in ("conversation", "dialogue", "chat") or "world_memory_rag" not in saved_to:
            try:
                from modules.cognitive_memory.services.chat_rag import get_default as _get_chat_rag

                rag = _get_chat_rag()
                if rag.ingest(person_id=subj, role="fact", text=cleaned_fact, kind=cat):
                    saved_to.append("chat_rag")
            except Exception:
                pass

        if not saved_to:
            return "Error: could not persist fact."
        return f"Remembered ({', '.join(saved_to)}): [{cat}:{subj}] {cleaned_fact}"

    def search_social_memory(self, name: str, query: str = "") -> str:
        try:
            from modules.cognitive_memory import get_default as _social_default

            db = _social_default()
        except Exception:
            return "Social memory unavailable."
        if db is None:
            return "Social memory unavailable."
        rec = db.persons.get_by_name(str(name or "").strip())
        if not rec:
            return f"No social record for {name}."
        pid = rec["id"]
        grouped = db.relationships.list_grouped(pid)
        moments = db.moments.top_for_person(pid, limit=10)
        snippets = [
            str(m.get("text", "")).strip()
            for m in moments
            if str(m.get("text", "")).strip()
        ]
        q = str(query or "").strip()
        if q and snippets:
            try:
                from modules.agent_core.services.semantic_index import rank

                ranked = rank(q, snippets, top_k=3)
                snippets = [snippets[idx] for idx, _ in ranked if idx < len(snippets)]
            except Exception:
                pass
        parts: List[str] = []
        trust = float(rec.get("trust_score", 0.0) or 0.0)
        parts.append(f"trust_score={trust:.2f}")
        for key in ("likes", "dislikes", "topics"):
            vals = (
                grouped.get(key, []) if isinstance(grouped.get(key, []), list) else []
            )
            if vals:
                parts.append(f"{key}: {', '.join(str(v) for v in vals[:6])}")
        if snippets:
            parts.append("moments: " + " | ".join(snippets[:3]))
        return "\n".join(parts) if parts else "No social memories found."
