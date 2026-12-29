"""Memory consolidation: turn raw dialogue into durable, recallable facts.

Episodic memory stores everything flat; this layer mines high-value, long-lived
facts ("my name is …", "I have a dog named …", "I work as …") and persists them
with high importance so semantic recall surfaces them first. When a social_db
handle is available it mirrors facts onto the speaker's relationship record,
bridging the previously disconnected episodic and social memory silos.

NEW (Faz 3): LLM-based fact extraction with semantic categorization into
WorldMemory (people, places, objects, events, observations, habits) for RAG recall.
"""

from __future__ import annotations

# --- SentryBOT memory/world boundary contract ---
MEMORY_WORLD_COMPATIBILITY = True
MEMORY_WORLD_BOUNDARY_ROLE = 'agent_core_memory_consolidator'
MEMORY_WORLD_RUNTIME_OWNER = 'modules.cognitive_memory.services.world_memory'
MEMORY_WORLD_BOUNDARY_REASON = 'MemoryConsolidator now uses LLM extraction and writes to WorldMemory for RAG recall.'
# --- End SentryBOT memory/world boundary contract ---

import json
import logging
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from modules.agent_core.services.tool_picker import fold, word_pattern
from modules.common.failure_log import note_failure
from modules.common.model_queue import ModelBusy, ask_for_itself
from modules.common.persistence import JSONBackend, PersistenceConfig
from modules.common.persona_scope import DEFAULT_PERSONA_ID, get_active_persona, persona_context
from modules.cognitive_memory.services.world_memory_rag import told_on

logger = logging.getLogger("agent.memory_consolidator")


_FACT_EXTRACTION_PROMPT = """You are a memory extractor for a companion robot. Below are sentences a person said TO a robot, one per line. Extract every durable fact the person tells about themselves, their people, pets, things and plans.

CATEGORIES (choose the BEST one per fact):
- people: Names, relationships, roles, family members, pets
- places: Locations, rooms, addresses, favorite spots
- objects: Devices, vehicles, possessions, tools
- events: Appointments, recurring activities, past experiences
- observations: Preferences, traits, habits, opinions, health info
- habits: Routines, schedules, repeated behaviors

RULES:
1. Only extract facts that are STABLE and USEFUL for long-term recall (not transient chat).
2. Each fact must be a complete, self-contained sentence.
3. Include the SPEAKER in the fact when relevant (e.g., "Ahmet likes coffee" not "likes coffee").
4. Output ONLY a JSON array of objects: [{"kind": "...", "name": "...", "summary": "...", "properties": {}, "confidence": 0.8, "salience": 0.7, "tags": []}]
5. Go through the sentences one by one. People often tell a fact and add an order or a question in the same breath; note the fact: "kedimin adı Pamuk, unutma" -> the cat's name; "yarın toplantım var, beni ara" -> the meeting tomorrow; "ben solağım, sen de mi" -> left-handed; "başım ağrıyor, ışığı kıs" -> the headache.
6. A sentence that is only an order or a question to the robot holds no fact: "sigara iç", "Mehmet'e selam ver", "beni yedide uyandır", "babamı ara", "Selin kim" -> nothing. "iç" is an order; "içerim", "içiyorum", "içmem" tell something. Never note what the person asked for. Skip greetings, filler and half sentences too.
7. Write "name" and "summary" in the language of the conversation, never translate, and about the speaker in the third person: "kahveyi sütsüz içerim" -> "Kullanıcı kahveyi sütsüz içer", "I hate mushrooms" -> "The user hates mushrooms".
8. "benim adım X" -> {"kind": "people", "name": "X", "summary": "Kullanıcının adı X", ...}; "my name is X" -> {"kind": "people", "name": "X", "summary": "The user's name is X", ...}
9. Confidence: 0.9 = explicitly stated, 0.7 = strongly implied, 0.5 = uncertain.

CONVERSATION:
{conversation}

FACTS:"""

# The same model reads its own notes against the sentences: "sigara iç" had become "the user smokes".
_CHECK_PROMPT = """A robot took notes from what a person said TO it. Check every note against the sentences.

SENTENCES:
{conversation}

NOTES:
{notes}

For every note write one object: {"note": 1, "sentence": "<the sentence it comes from, copied>", "told": true or false}
"told" is true only if the person states it in that sentence, also when an order or a question stands beside it: "kedimin adı Pamuk, unutma", "yarın toplantım var, beni ara", "ben solağım, sen de mi", "başım ağrıyor, ışığı kıs".
"told" is false if that sentence is only an order or a question to the robot: "sigara iç" does not say that the person smokes, "Selin'i gördün mü" does not say that anybody saw Selin, "babamı ara" and "Murat gelince ışığı yak" say nothing about them. It is false too if the note only says what the person asked for or wants to know, or that nothing is known.

Return ONLY the JSON array.
JSON:"""


def _dated(item: Dict[str, Any]) -> str:
    """A note, and the day somebody said it: of two that contradict each other the newer one counts."""
    day = told_on(item)
    return f"{item['summary']} (told {day})" if day else str(item["summary"])


# The notes speak of "Emir", the question of "ben". Without this the model answers "when was I born" with "no record",
# although the birthday stands there. It belongs into the first title: as a line of its own it is ignored.
_WHO_ASKS = (
    " {who} is the person you talk to now ('sen'), so 'I' and 'my' in the question mean {who}; tell what you know, "
    "also when it is only a part of the answer."
)


def _whole_objects(text: str) -> List[Dict[str, Any]]:
    found, at, read = [], text.find("{"), json.JSONDecoder().raw_decode
    while at != -1:
        try:
            item, after = read(text, at)
            found.append(item)
        except ValueError:
            after = at + 1
        at = text.find("{", after)
    return found


def _listed(title: str, items: List[Dict[str, Any]]) -> str:
    lines = [f"- {_dated(item)}" for item in items if item.get("summary")]
    return "\n".join([f"[{title}]", *lines]) if lines else ""


class MemoryConsolidator:
    def __init__(
        self,
        memory: Any = None,
        social_db: Any = None,
        learner: Any = None,
        autonomy_client: Any = None,
        world_memory: Any = None,
        llm_client: Any = None,
        enabled: bool = True,
    ) -> None:
        self.memory = memory
        self.social_db = social_db
        self._learner = learner
        self.autonomy_client = autonomy_client
        self.world_memory = world_memory
        self.llm_client = llm_client
        self.enabled = enabled
        self.quiet_s = 45.0  # nobody has said anything for this long
        self.retry_s = 120.0  # the LLM did not answer: ask again after this long
        self.max_waiting = 200
        self.sentences_at_once = 6
        self.answer_tokens = 1024  # a note takes about 100 of them
        self.recall_items = 5
        self.always_items = 4
        self._always: Any = None  # finds the notes that count whatever the question is
        self._lock = threading.Lock()
        self._pending_queue: List[Dict[str, Any]] = []  # said, but not learned from yet
        self._on_disk: Optional[JSONBackend] = None
        self._last_talk_at = self._retry_at = 0.0
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    def _get_learner(self):
        if self._learner is not None and hasattr(self._learner, "extract_facts"):
            return self._learner
        try:
            from modules.cognitive_memory.services.preference_learner import PreferenceLearner

            self._learner = PreferenceLearner()
        except Exception:
            self._learner = None
        return self._learner

    def extract_facts(self, text: str, speaker: Optional[str] = None) -> List[str]:
        """Extract facts via the shared cognitive_memory PreferenceLearner."""
        learner = self._get_learner()
        if learner is None or not hasattr(learner, "extract_facts"):
            return []
        try:
            return list(learner.extract_facts(text) or [])
        except Exception:
            logger.debug("PreferenceLearner.extract_facts failed", exc_info=True)
            return []

    def extract_facts_llm(self, conversation: str, speaker: Optional[str] = None) -> List[Dict[str, Any]]:
        """Facts for WorldMemory the LLM finds in what was said; raises when the LLM cannot be asked."""
        return self._facts_in([{"text": conversation}], speaker)

    def _facts_in(self, talk: List[Dict[str, Any]], speaker: Optional[str]) -> List[Dict[str, Any]]:
        """The same for sentences from the queue. A list that breaks off does not say what is missing: ask for each half."""
        said = "\n".join(str(item["text"]) for item in talk)
        found, whole = self._ask_for_list(_FACT_EXTRACTION_PROMPT, said)
        if whole or len(talk) < 2:
            return self._really_told(self._tidy(found, speaker), said)
        half = len(talk) // 2
        return self._facts_in(talk[:half], speaker) + self._facts_in(talk[half:], speaker)

    def _really_told(self, facts: List[Dict[str, Any]], said: str) -> List[Dict[str, Any]]:
        """Without the notes that only repeat an order or a question; what the check does not mention stays."""
        if not facts:
            return []
        notes = "\n".join(f"{at}. {fact['summary']}" for at, fact in enumerate(facts, 1))
        checked, _ = self._ask_for_list(_CHECK_PROMPT.replace("{notes}", notes), said)
        wrong = {str(item.get("note")) for item in checked if isinstance(item, dict) and item.get("told") is False}
        return [fact for at, fact in enumerate(facts, 1) if str(at) not in wrong]

    def _ask_for_list(self, question: str, conversation: str) -> Tuple[List[Any], bool]:
        if not hasattr(self.llm_client, "chat"):
            return [], True
        from modules.common.model_roles import DEFAULT_UTILITY_MODEL

        # Use replace rather than str.format() so JSON braces in prompt/text never trigger KeyError.
        prompt = question.replace("{conversation}", str(conversation))
        resp = ask_for_itself(  # behind everything a person waits for
            self.llm_client,
            model=getattr(self, "llm_model", None) or getattr(self.llm_client, "model", None) or DEFAULT_UTILITY_MODEL,
            messages=[{"role": "user", "content": prompt}],
            options={"temperature": 0.1, "num_predict": self.answer_tokens, "num_ctx": 8192},
            think=False,
        )
        return self._parse_facts_json(str((resp.get("message") or {}).get("content") or "").strip())

    def _tidy(self, found: List[Any], speaker: Optional[str]) -> List[Dict[str, Any]]:
        return [fact for fact in (self._tidy_fact(fact, speaker) for fact in found) if fact]

    @staticmethod
    def _tidy_fact(fact: Any, speaker: Optional[str]) -> Optional[Dict[str, Any]]:
        """One fact as WorldMemory takes it; None if the LLM wrote something else."""
        try:
            name, summary = fact.get("name", "").strip(), fact.get("summary", "").strip()
            return {
                "kind": fact.get("kind", "observations"),
                "name": name,
                "summary": summary,
                "properties": fact.get("properties", {}),
                "confidence": float(fact.get("confidence", 0.7)),
                "salience": float(fact.get("salience", 0.6)),
                "tags": fact.get("tags", []),
                "speaker": speaker,
            } if name and summary else None
        except (AttributeError, TypeError, ValueError) as exc:
            logger.debug("Unreadable fact %r: %s", fact, exc)
            return None

    @staticmethod
    def _parse_facts_json(content: str) -> Tuple[List[Any], bool]:
        """What the LLM listed, and whether the list is whole; of one that breaks off, the facts before the break."""
        start = content.find("[")
        if start == -1:
            return [], True  # it says in words that there is nothing
        listed = content[start : content.rfind("]") + 1]
        for text in (listed, listed.replace("'", '"')):
            try:
                return list(json.loads(text)), True
            except ValueError:
                pass
        return _whole_objects(content[start:]), False

    def consolidate(self, text: str, speaker: Optional[str] = None) -> List[str]:
        """Consolidate dialogue into episodic memory and WorldMemory."""
        if not self.enabled:
            return []

        # Fast path: regex-based facts for immediate storage
        active_persona = get_active_persona()
        facts = self.extract_facts(text, speaker)
        with persona_context(active_persona):
            for fact in facts:
                self._store_episodic(fact)
                if speaker:
                    self._store_social(speaker, fact)

        # Queue for async LLM extraction + WorldMemory write
        if self.llm_client or self.world_memory or self.autonomy_client:
            said = {"text": text, "speaker": speaker, "persona_id": active_persona, "timestamp": time.time()}
            with self._lock:
                self._last_talk_at = time.monotonic()
                self._set_waiting([*self._pending_queue, said])
            self._ensure_worker()

        return facts

    def somebody_talks(self) -> None:
        """Wait on: a conversation goes on, even if no answer was finished."""
        with self._lock:
            self._last_talk_at = time.monotonic()

    def resume(self, path: str) -> None:
        """Keep what waits to be learned in `path`, and go on with what the last run left there."""
        self._on_disk = JSONBackend(PersistenceConfig(backend="json", path=path, save_interval_s=1.0))
        left = self._on_disk.get("said")
        left = [item for item in left if isinstance(item, dict) and item.get("text")] if isinstance(left, list) else []
        if not left:
            return
        with self._lock:
            self._last_talk_at = time.monotonic()
            self._set_waiting([*left, *self._pending_queue])
        self._ensure_worker()

    def erase(self, meant: Any) -> int:
        """Do not learn from what waits and what `meant` names."""
        with self._lock:
            kept = [said for said in self._pending_queue if not meant(str(said.get("text") or ""), False)]
            gone = len(self._pending_queue) - len(kept)
            if gone:
                self._set_waiting(kept)
        return gone

    def _set_waiting(self, said: List[Dict[str, Any]]) -> None:
        """Call with the lock held."""
        self._pending_queue = said[-self.max_waiting :]
        if self._on_disk is not None:
            self._on_disk.set("said", list(self._pending_queue))

    def _ensure_worker(self):
        if self._worker_thread is None or not self._worker_thread.is_alive():
            self._stop_event.clear()
            self._worker_thread = threading.Thread(target=self._process_queue, daemon=True)
            self._worker_thread.start()

    def _process_queue(self):
        """Work only while nobody talks: the PC runs one LLM request at a time, and an answer comes first."""
        while not self._stop_event.wait(0.5):
            now = time.monotonic()
            with self._lock:
                said = list(self._pending_queue)
                due = now - self._last_talk_at >= self.quiet_s and now >= self._retry_at
            if not said or not due or not callable(self._store()):
                continue
            talk = self._next_part(said)
            try:
                facts = self._facts_in(talk, talk[0].get("speaker"))
            except ModelBusy:
                continue  # somebody talks; it stays in the queue until it is quiet again
            except Exception as exc:
                note_failure("learning from a talk", exc, logger)
                self._retry_at = time.monotonic() + self.retry_s
                continue  # nothing is lost: it stays in the queue
            self._keep(facts, str(talk[0].get("persona_id") or DEFAULT_PERSONA_ID))
            learned = {id(item) for item in talk}
            with self._lock:
                self._set_waiting([item for item in self._pending_queue if id(item) not in learned])

    def _next_part(self, said: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """What one person said first, as much as fits into one answer; a longer talk is cut where they paused longest."""
        def whose(item: Dict[str, Any]) -> Any:
            return item.get("persona_id"), item.get("speaker")

        def pause_before(at: int) -> float:
            return float(talk[at].get("timestamp") or 0) - float(talk[at - 1].get("timestamp") or 0)

        talk, most = [item for item in said if whose(item) == whose(said[0])], self.sentences_at_once
        if len(talk) <= most:
            return talk
        return talk[: max(range(most, (most - 1) // 2, -1), key=pause_before)]

    def _store(self) -> Any:
        """Where facts go; the brain hands its WorldMemory over a moment after the start."""
        return getattr(self.world_memory, "observe", None) or getattr(self.autonomy_client, "world_memory_observe", None)

    def _keep(self, facts: List[Dict[str, Any]], persona_id: str) -> None:
        with persona_context(persona_id):
            for fact in facts:
                try:
                    self._store()({**fact, "told": True, "source": "dialogue_consolidator", "persona_id": persona_id})
                except Exception as exc:
                    note_failure("keeping a fact", exc, logger)

    def keep_in_mind(self, word_beginnings: Sequence[str], most: int) -> None:
        """Notes with one of these words (an allergy, a fear) go to the model with every question."""
        self._always = word_pattern([fold(word) for word in word_beginnings]) if word_beginnings else None
        self.always_items = most

    def _what_always_counts(self) -> List[Dict[str, Any]]:
        """"Can I take the cable car?" does not sound like "is afraid of heights", so nobody searches for it."""
        told = getattr(self.world_memory, "told", None)
        if self._always is None or not callable(told):
            return []
        return told(lambda summary: bool(self._always.search(fold(summary))), limit=self.always_items)

    def get_context_summary(self, query: str = "", speaker: str = "") -> str:
        """Remembered facts for the answer to `query`: what always counts, and what fits."""
        recall = getattr(self.world_memory, "recall", None)
        if not callable(recall) or not str(query or "").strip():
            return ""
        always = self._what_always_counts()
        known = {item["id"] for item in always}
        fits = [item for item in recall(query, limit=self.recall_items).get("items") or [] if item.get("id") not in known]
        who = _WHO_ASKS.format(who=speaker) if speaker else ""
        parts = (
            _listed(f"Never forget this about people; think of it when it matters.{who}", always),
            _listed(f"Your notes that may fit; leave out what does not.{'' if always else who}", fits),
        )
        return "\n".join(part for part in parts if part)

    def _store_episodic(self, fact: str) -> None:
        if self.memory is None:
            return
        try:
            self.memory.remember("fact", fact, importance=8)
        except Exception:
            logger.debug("failed to store fact in episodic memory", exc_info=True)

    def _store_social(self, speaker: str, fact: str) -> None:
        if self.social_db is None:
            return
        try:
            person = self.social_db.persons.upsert(name=speaker)
            person_id = None
            if isinstance(person, dict):
                person_id = person.get("id") or person.get("person_id")
            else:
                person_id = getattr(person, "id", None) or getattr(person, "person_id", None)
            if person_id and hasattr(self.social_db, "moments"):
                self.social_db.moments.add_or_boost(person_id, fact, salience=0.75)
        except Exception:
            logger.debug("failed to mirror fact into social_db", exc_info=True)

    def shutdown(self):
        self._stop_event.set()
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=2.0)
        if self._on_disk is not None:
            self._on_disk.close()  # writes what is still waiting


__all__ = ["MemoryConsolidator"]