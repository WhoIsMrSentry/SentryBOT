from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from typing import Any, Dict, Optional, Tuple

from modules.agent_core.services.sentence_model import SentenceModel
from modules.agent_core.services.system1_engine import System1Decision
from modules.agent_core.services.system1_examples import FEELINGS, FELT, SAYINGS, TALK
from modules.agent_core.services.system1_rules import (
    is_conversational_query,
    is_negated_command,
    urgency_bonus,
)

logger = logging.getLogger("agent.system1_embed")

DEFAULT_MODEL = "models/multilingual-e5-small"

_TALK = [index for index, saying in enumerate(SAYINGS) if saying.part == TALK]
_COMMANDS = [index for index, saying in enumerate(SAYINGS) if saying.part != TALK]
_CALM = [index for index, saying in enumerate(SAYINGS) if saying.words not in FELT]

# How far the closest command is ahead of the closest talk (or the other way round). Measured with 54 plain and 19
# command sentences that are not among the examples: from 0.01 on 2 were taken for a command, from 0.04 on none.
_SURE_LEAD = 0.01
_CLEAR_LEAD = 0.04


def _confidence(lead: float) -> float:
    """0.55 (`threshold_module`) for a sure lead, 0.80 (`threshold_direct`) for a clear one."""
    return max(0.0, min(0.98, 0.55 + (lead - _SURE_LEAD) * 0.25 / (_CLEAR_LEAD - _SURE_LEAD)))

# Default action parameter hints for indirect/implied Turkish anchors
_ANCHOR_ACTION_HINTS: Dict[str, Dict[str, Any]] = {
    "ortam çok karanlık oldu": {"tool": "set_lights", "color": "white", "effect": "SOLID"},
    "ortam zifiri karanlık hiçbir şey göremiyorum": {"tool": "set_lights", "color": "white", "effect": "SOLID"},
    "burası çok karanlık önümü göremiyorum": {"tool": "set_lights", "color": "white", "effect": "SOLID"},
    "gözüm önümü görmüyor biraz aydınlat": {"tool": "set_lights", "color": "white", "effect": "SOLID"},
    "bu ışık çok parlak gözümü aldı biraz kıs": {"tool": "set_lights", "color": "orange", "effect": "BREATHE"},
    "gözlerim kamaştı ışığı azalt": {"tool": "set_lights", "color": "orange", "effect": "BREATHE"},
    "gece lambasını yak": {"tool": "set_lights", "color": "orange", "effect": "BREATHE"},
    "film izleyeceğiz loş bir ortam yap": {"tool": "set_lights", "color": "purple", "effect": "BREATHE"},
    "parti havası yarat renkli ışıklar yansın": {"tool": "set_lights", "color": "cyan", "effect": "TWINKLE"},
    "uyuyacağım ışıkları söndür": {"tool": "set_lights", "color": "off", "effect": "OFF"},
    "sol taraftan garip bir ses geldi oraya bak": {"tool": "move_head", "direction": "left"},
    "sağ tarafta bir tıkırtı var oraya dön": {"tool": "move_head", "direction": "right"},
    "tavana bak yukarıda bir şey var": {"tool": "move_head", "direction": "up"},
    "yere bak aşağıda ne düştü": {"tool": "move_head", "direction": "down"},
}

_LIGHT_COLOR_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("off", ("kapat", "söndür", "sondur", "kapansın", "turn off", "shut off", "lights off", "ışıkları kapat", "isiklari kapat")),
    ("red", ("kırmızı", "kirmizi", "kızıl", "kizil", "red")),
    ("blue", ("mavi", "lacivert", "blue")),
    ("green", ("yeşil", "yesil", "green")),
    ("yellow", ("sarı", "sari", "altın", "yellow", "gold")),
    ("purple", ("mor", "eflatun", "lila", "purple", "violet")),
    ("cyan", ("turkuaz", "camgöbeği", "cyan", "aqua")),
    ("orange", ("turuncu", "kehribar", "gece lambası", "gece lambasi", "orange", "amber")),
    ("pink", ("pembe", "pink", "magenta")),
    ("white", ("beyaz", "aydınlat", "aydinlat", "karanlık", "karanlik", "white", "bright")),
)

_LIGHT_EFFECT_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("OFF", ("kapat", "söndür", "sondur", "kapansın", "turn off", "shut off", "lights off")),
    ("RAINBOW", ("gökkuşağı", "gokkusagi", "rengarenk", "rainbow")),
    ("TWINKLE", ("twinkle", "parılda", "parilda", "yıldız", "yildiz", "parti", "yanıp sön", "yanip son", "blink")),
    ("BREATHE", ("nefes", "breathe", "breathing", "loş", "los", "gece lambası", "gece lambasi", "kıs", "azalt", "dim")),
    ("PULSE", ("nabız", "nabiz", "pulse", "kalp")),
    ("SOLID", ("sabit", "solid", "düz", "duz")),
)

_HEAD_DIRECTION_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("left", ("sola", "sol tarafa", "sol taraftan", "sol ", "left")),
    ("right", ("sağa", "saga", "sağ tarafa", "sağ tarafta", "sağ ", "sag ", "right")),
    ("up", ("yukarı", "yukari", "tavana", "tavan", "kaldır", "kaldir", "up")),
    ("down", ("aşağı", "asagi", "yere", "indir", "down")),
    ("center", ("ortala", "orta", "merkez", "ileri", "karşıya", "karsiya", "önüne", "center", "forward", "front")),
)

_DEGREE_RE = re.compile(r"\b(\d{1,3})\s*(?:derece|deg|degree|degrees|°)?\b", re.IGNORECASE)


def extract_action_slots(text: str, target_module: str) -> Optional[Dict[str, Any]]:
    """Extract structured tool parameters from Turkish/English natural language commands."""
    raw = str(text or "").strip()
    if not raw:
        return None
    low = f" {raw.lower()} "
    mod = str(target_module or "").strip().lower()

    if mod in {"neopixel", "lights", "led", "visual_output"}:
        color: Optional[str] = None
        effect: Optional[str] = None
        for canonical_color, keywords in _LIGHT_COLOR_KEYWORDS:
            if any(kw in low for kw in keywords):
                color = canonical_color
                break
        for canonical_effect, keywords in _LIGHT_EFFECT_KEYWORDS:
            if any(kw in low for kw in keywords):
                effect = canonical_effect
                break
        if color is None and effect is None:
            if any(kw in low for kw in ("ışık", "isik", "ışığı", "isigi", "led", "light", "lambayı", "lambayi", "aç", "yak")):
                color = "white"
                effect = "SOLID"
            else:
                return None
        if color == "off" or effect == "OFF":
            return {"tool": "set_lights", "color": "off", "effect": "OFF"}
        if color is None:
            if effect == "BREATHE" and any(kw in low for kw in ("loş", "los")):
                color = "purple"
            elif effect == "BREATHE" and any(kw in low for kw in ("kıs", "azalt", "dim", "gece")):
                color = "orange"
            elif effect in {"TWINKLE", "RAINBOW"}:
                color = "cyan"
            else:
                color = "white"
        if effect is None:
            effect = "SOLID"
        return {"tool": "set_lights", "color": color, "effect": effect}

    if mod in {"arduino_serial", "arduino", "piservo", "head", "hardware"}:
        direction: Optional[str] = None
        for canonical_dir, keywords in _HEAD_DIRECTION_KEYWORDS:
            if any(kw in low for kw in keywords):
                direction = canonical_dir
                break
        if direction is None:
            tokens = set(re.findall(r"\w+", low))
            if "sol" in tokens:
                direction = "left"
            elif "sağ" in tokens or "sag" in tokens:
                direction = "right"
        if direction is None:
            return None
        slots: Dict[str, Any] = {"tool": "move_head", "direction": direction}
        match = _DEGREE_RE.search(low)
        if match:
            try:
                deg = int(match.group(1))
                if 0 <= deg <= 180:
                    slots["angle"] = deg
            except (TypeError, ValueError):
                pass
        return slots

    if mod in {"display", "visual_output", "screen"}:
        if any(kw in low for kw in ("temizle", "clear display", "clear screen", "ekranı boşalt")):
            return {"tool": "display_clear"}
        if any(kw in low for kw in ("çiz", "ciz", "oluştur", "olustur", "görsel", "gorsel", "draw", "generate", "artwork", "illustrate")):
            return {"tool": "generate_display_image"}
        return None

    return None


class System1EmbedEngine:
    """The fast decision by meaning: is the closest known sentence a command or plain talk, and how clearly?

    The memories use the same model (`embed_vector`), so it is loaded only once.
    """

    _instance: Optional["System1EmbedEngine"] = None
    _instance_lock = threading.Lock()

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        self._apply_config(cfg)
        self._matrix: Any = None
        self._feelings: Any = None
        self._lock = threading.Lock()
        self._load_attempted = False
        self._is_available = False

    def _apply_config(self, cfg: Optional[Dict[str, Any]]) -> None:
        cfg = cfg or {}
        self.enabled = bool(cfg.get("enabled", True))
        self.model_path = str(cfg.get("model_path", DEFAULT_MODEL))
        self.threshold_direct = float(cfg.get("threshold_direct", 0.80))
        self.threshold_module = float(cfg.get("threshold_module", 0.55))
        self.model = SentenceModel(self.model_path)

    @classmethod
    def get_instance(cls, cfg: Optional[Dict[str, Any]] = None) -> "System1EmbedEngine":
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls(cfg)
            elif isinstance(cfg, dict) and cfg and not cls._instance._load_attempted:
                cls._instance._apply_config(cfg)
            return cls._instance

    @property
    def is_available(self) -> bool:
        return self.enabled and self._ensure_loaded()

    def _ensure_loaded(self) -> bool:
        if self._is_available or not self.enabled:
            return self._is_available and self.enabled
        with self._lock:
            if not self._load_attempted:
                self._load_attempted = True
                self._is_available = self._load()
            return self._is_available

    def _load(self) -> bool:
        started = time.perf_counter()
        if not self.model.is_there:
            logger.warning(
                "no sentence model in %s: memories are found by their words only "
                "(python scripts/setup/install_sentence_model.py)",
                self.model_path,
            )
            return False
        if not self.model.load():
            return False
        self._matrix, self._feelings = self._known_sentences()
        logger.info("sentence model %s ready in %.0f ms", self.model.name, (time.perf_counter() - started) * 1000.0)
        return True

    def _known_sentences(self) -> Tuple[Any, Any]:
        """The vectors of all examples, kept beside the model so that the next start does not work them out again."""
        import numpy as np

        kept = self.model.folder / "anchors_cache.npz"
        mark = hashlib.sha256(repr((self.model.name, SAYINGS, FEELINGS)).encode("utf-8")).hexdigest()
        try:
            with np.load(kept, allow_pickle=False) as cache:
                if str(cache["mark"].item()) == mark:
                    return cache["sayings"], cache["feelings"]
        except (OSError, KeyError, ValueError):
            pass
        sayings = self.model.statements([saying.words for saying in SAYINGS])
        feelings = self.model.statements([said for _, said in FEELINGS])
        try:
            np.savez(kept, mark=np.array(mark), sayings=sayings, feelings=feelings)
        except OSError as exc:
            logger.debug("the example vectors were not kept: %s", exc)
        return sayings, feelings

    @staticmethod
    def _feeling(felt: Any, scores: Any) -> Tuple[str, float]:
        """Closer to a felt sentence than to every calm one."""
        lead = float(felt.max() - scores[_CALM].max())
        name = FEELINGS[int(felt.argmax())][0]
        if name == "neutral" or lead < _SURE_LEAD:
            return "neutral", 0.55
        return name, round(min(0.95, 0.60 + (lead - _SURE_LEAD) * 10.0), 3)

    def decide(self, text: str) -> Optional[System1Decision]:
        if not self._ensure_loaded():
            return None
        cleaned = str(text or "").strip()
        if not cleaned:
            return None
        t0 = time.perf_counter()
        query_vec = self.model.question(cleaned)
        if query_vec is None:
            return None
        scores = self._matrix @ query_vec
        felt = self._feelings @ query_vec
        command, talk = float(scores[_COMMANDS].max()), max(float(scores[_TALK].max()), float(felt.max()))
        saying = SAYINGS[max(_COMMANDS if command > talk else _TALK, key=scores.__getitem__)]
        lead = abs(command - talk)
        target, matched_sample = saying.part, saying.words
        module_conf = _confidence(lead)
        if module_conf < self.threshold_module:
            self._log_dec(cleaned, target, module_conf, t0, rejected=True)
            return None

        affect_label, affect_conf = self._feeling(felt, scores)
        negated = is_negated_command(cleaned)
        conversational = is_conversational_query(cleaned)
        if negated or conversational:
            is_direct = False
            if negated and target != "system2_chat":
                target = "system2_chat"
        elif affect_label != "neutral" and affect_conf >= 0.80 and module_conf < affect_conf:
            target = "system2_chat"
            is_direct = False
        else:
            is_direct = bool(saying.at_once and module_conf >= self.threshold_direct)
            if target == "emergency_stop" and is_direct:
                if module_conf < max(self.threshold_direct, 0.85) and urgency_bonus(cleaned) <= 0.0:
                    target = "system2_chat"
                    is_direct = False

        direct_conf = round(module_conf if is_direct else max(0.65, 1.0 - module_conf * 0.3), 3)

        urg_bonus = urgency_bonus(cleaned)
        if target == "emergency_stop" and is_direct:
            urg_score = max(2.8, urg_bonus)
            urg_conf = max(0.86, round(module_conf, 3))
        else:
            urg_score = urg_bonus
            urg_conf = 0.65

        reason = "embedding_direct" if is_direct else "embedding_conversation"
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        action_hint = None
        if is_direct:  # the words themselves first: the closest example may be about the other side
            action_hint = extract_action_slots(cleaned, target) or _ANCHOR_ACTION_HINTS.get(matched_sample)
        raw_answers: Dict[str, Any] = {
            "backend": "embed",
            "rule": reason,
            "matched_anchor": matched_sample,
            "raw_similarity": round(float(scores.max()), 4),
            "lead": round(lead, 4),
            "target_module": {
                "type": "choice",
                "choice": target,
                "confidence": round(module_conf, 3),
            },
            "is_direct_command": {
                "type": "choice",
                "choice": "direct_action" if is_direct else "conversation",
                "confidence": direct_conf,
            },
            "affective_event": {
                "type": "choice",
                "choice": affect_label,
                "confidence": affect_conf,
            },
        }
        if action_hint:
            raw_answers["action_hint"] = dict(action_hint)
        decision = System1Decision(
            target_module=target,
            module_confidence=round(module_conf, 3),
            is_direct_command=is_direct,
            direct_confidence=direct_conf,
            affective_event=affect_label,
            affect_confidence=affect_conf,
            urgency_score=urg_score,
            urgency_confidence=urg_conf,
            inference_ms=elapsed_ms,
            raw_answers=raw_answers,
            suggested_tool=saying.tool if target == saying.part else None,
        )
        logger.debug(
            "embed decision: target=%s direct=%s affect=%s score=%.3f conf=%.3f in %.2fms",
            target,
            is_direct,
            affect_label,
            float(scores.max()),
            module_conf,
            elapsed_ms,
        )
        return decision

    def _log_dec(self, cleaned: str, label: str, conf: float, t0: float, rejected: bool = False) -> None:
        logger.debug(
            "embed %s intent=%s conf=%.3f in %.2fms",
            "rejected" if rejected else "accepted",
            label,
            conf,
            (time.perf_counter() - t0) * 1000.0,
        )

    def embed_vector(self, text: str) -> Any:
        """Of a question, or with "passage:" in front of it of something that is kept."""
        if not self._ensure_loaded():
            return None
        kept = str(text or "").strip().lower().startswith("passage:")
        return self.model.statement(text) if kept else self.model.question(text)

    def embed_passage(self, text: str) -> Any:
        return self.model.statement(text) if self._ensure_loaded() else None

    def get_telemetry(self) -> Dict[str, Any]:
        return {
            "available": self._is_available,
            "backend": "onnxruntime" if self._is_available else "none",
            "model_path": self.model_path,
            "corpus_size": len(SAYINGS),
            "affect_corpus_size": len(FEELINGS),
            "thresholds": [self.threshold_module, self.threshold_direct],
        }


__all__ = ["System1EmbedEngine", "extract_action_slots"]
