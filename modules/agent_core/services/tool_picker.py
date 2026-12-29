"""Chooses the few tools a question can need, instead of sending all of them with every question.

The robot knows about 50 tools; describing them costs four times as many characters as the rest of the
prompt and makes a small model choose worse. A short fixed list always comes first, so that Ollama can
reuse its work on it, and the tools the words point at follow. What is missing the model can ask for
with `find_tool`.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

FIND_TOOL = "find_tool"

# Order matters: it is the unchanging start of every request.
CORE_TOOLS: Tuple[str, ...] = (
    "get_sensor_data",
    "describe_scene",
    "search_memory",
    "remember_fact",
    "web_search",
)

FIND_TOOL_SCHEMA: Dict[str, Any] = {
    "type": "function",
    "function": {
        "name": FIND_TOOL,
        "description": (
            "Only part of your abilities is listed here. If the user wants something no listed tool can do "
            "(move, lights, laser, map, screen, faces, persona...), say what is needed and the matching tools are added."
        ),
        "parameters": {
            "type": "object",
            "properties": {"need": {"type": "string", "description": "What has to be done, in a few English words."}},
            "required": ["need"],
        },
    },
}

NOTHING_TO_ADD = "All your tools are listed already. Use one of them, or answer without a tool."

# (tools, most useful first; word beginnings that point at them, "$" marks a whole word).
# Text is compared without Turkish letters and capitals: "Işığı" is "isigi".
_GROUPS: Tuple[Tuple[Tuple[str, ...], Tuple[str, ...]], ...] = (
    (
        ("set_lights",),
        ("isik", "isig", "led", "lamba", "renk", "reng", "kirmizi", "mavi", "yesil", "sari$", "mor$", "beyaz", "turuncu",
         "pembe", "karanlik", "aydinlat", "parlak", "sondur", "light", "lamp", "color", "colour", "bright", "dark",
         "dim$", "red$", "blue$", "green$", "yellow$", "purple$", "orange$", "pink$", "white$"),
    ),
    (
        ("move_head", "focus_person"),
        ("kafa", "basini$", "basin$", "bak$", "baksana", "bakar", "bakin", "yukari", "asagi", "saga$", "sola$", "head$",
         "look", "left$", "right$", "up$", "down$", "nod$"),
    ),
    (
        ("move_body", "robot_posture"),
        ("ileri", "geri", "yuru", "cekil", "yaklas", "uzaklas", "don$", "donsene", "dur$", "git$", "gidel", "gitsene", "gel$",
         "gelsene", "walk", "drive", "forward", "backward", "back$", "closer", "move", "turn$", "come$", "stop$"),
    ),
    (("robot_posture",), ("otur", "kalk", "ayaga", "cok$", "comel", "egil", "sit$", "stand", "crouch", "posture")),
    (("move_ears",), ("kulak", "kulag", "ear$", "ears$")),
    (("control_laser",), ("lazer", "laser")),
    (
        ("ask_vlm_about_scene", "get_visual_context", "get_vision", "read_text_ocr"),
        ("gor$", "goru", "gore", "kamera", "elimde", "ustumde", "karsinda", "onumde", "odada", "fotograf", "see$", "camera",
         "holding", "wearing", "photo", "watch$", "in front"),
    ),
    (
        ("find_object",),
        ("nerede$", "nerde$", "neredeydi$", "nereye koy", "nereye gitti", "nereye birak", "neresinde", "bul$", "bulam", "bulab",
         "bulur", "buldun", "kayip", "kaybet", "kaybol", "ariyor", "gordun", "where is", "where's", "where are my",
         "where are the", "where did i", "find$", "lost$", "lose$", "missing", "looking for", "did you see", "have you seen"),
    ),
    (("read_text_ocr",), ("oku$", "okur", "okusana", "yazi$", "yaziy", "yazan", "metin", "tabela", "read", "text$", "sign$", "label")),
    (
        ("remember_person", "search_social_memory", "register_face", "focus_person", "update_person_relationship"),
        ("yuz", "tani$", "taniy", "tanis", "tanit", "kim$", "kimi$", "kimsin", "kardes", "annem", "babam", "arkadas", "esim$",
         "oglum", "kizim", "hakkinda", "face", "who$", "friend", "brother", "sister", "mother", "father", "wife$",
         "husband", "about$", "person"),
    ),
    (("start_owner_follow", "stop_follow"), ("takip", "takib", "pesim", "follow")),
    (
        ("pathfind", "get_location", "list_locations", "update_location", "connect_locations"),
        ("neredesin", "neredeyiz", "neresi", "mutfa", "salon", "koridor", "banyo", "odaya", "odasi", "harita", "konum", "burasi", "yolu$",
         "map$", "location", "kitchen", "room$", "where are you", "where are we", "where am i", "route", "place$", "go to"),
    ),
    (
        ("tell_when", "stop_telling", "list_reminders"),
        ("haber ver", "haberim ol", "haberdar", "gelirse", "gelince", "geldiginde", "gelir gelmez", "girerse", "girince", "giderse",
         "gidince", "gorursen", "gorunce", "azalinca", "azalirsa", "uyar$", "uyarir", "goz kulak", "nobet", "bekcilik",
         "yokken", "neyi takip", "neleri takip", "neyi bekli", "neleri bekli", "tell me when", "tell me if", "let me know", "warn me", "alert me", "keep an eye", "watch for", "while i was"),
    ),
    (
        ("set_reminder", "list_reminders", "cancel_reminder"),
        ("hatirlat", "alarm", "zamanlayici", "kronometre", "sayac", "uyandir", "dakika", "dakka", "saniye", "saat son",
         "saate$", "gun sonra", "remind", "timer", "wake me", "minute", "countdown", "in an hour"),
    ),
    (
        ("get_weather",),
        ("hava", "yagmur", "yagis", "yagacak", "kar yag", "kac derece", "semsiye", "ruzgar", "firtina", "gunesli", "usur",
         "ne giy", "weather", "rain", "snow", "umbrella", "forecast", "temperature", "cold$", "outside"),
    ),
    (
        ("set_volume",),
        ("sesini", "sesin$", "sesli", "yuksek ses", "alcak ses", "kisik ses", "kis$", "kisar", "kissana", "bagir", "duyam",
         "duyul", "hoparlor", "volume", "loud", "quiet", "hear you"),
    ),
    (
        ("forget_fact",),
        ("unut$", "unutur", "unutsana", "unutabil", "unutman", "sil$", "siler", "silsene", "silebil", "hafizandan",
         "aklindan", "forget", "delete", "erase"),
    ),
    (
        ("print_to_lcd", "generate_display_image", "oled_face", "get_display_status"),
        ("ekran", "lcd", "resim", "resmi", "ciz$", "cizer", "cizsene", "gorsel", "yaz$", "yazsana", "yazar", "goz",
         "screen", "display", "draw", "picture", "image", "write", "eyes$", "paint"),
    ),
    (("play_sound", "play_buzzer"), ("muzik", "sarki", "ses$", "sesi", "cal$", "calsana", "bip", "melodi", "music", "song", "sound", "beep", "buzzer", "sing$", "play")),
    (("speak",), ("soyle$", "soylesene", "tekrar", "say$", "repeat")),
    (("express_emotion", "set_emotion", "oled_face"), ("duygu", "ifade", "ol$", "gibi yap", "emotion", "mood$", "pretend", "act$")),
    (
        ("play_animation", "interaction_event", "queue_action", "cancel_action", "get_action_status"),
        ("dans", "animasyon", "numara", "gosteri", "marifet", "hapsir", "gerin", "dance", "animation", "trick",
         "sneeze", "stretch", "perform"),
    ),
    (
        ("stop_telling", "cancel_reminder", "list_reminders", "cancel_action"),
        ("iptal", "vazgec", "gerek yok", "gerek kalmadi", "cancel", "never mind", "no longer"),
    ),
    (
        ("set_persona", "search_persona_knowledge", "list_personas"),
        ("modu", "karakter", "kisilik", "persona", "glados", "gecmisin", "character", "personalit", "mode$"),
    ),
    (("get_last_rfid",), ("kart", "rfid", "card", "tag$")),
    (("fetch_webpage",), ("internet", "site", "web", "link", "sayfa", "url$", "haberler", "haberi", "son haber", "haber var", "haber oku", "arastir", "news", "page", "article")),
)

_FOLD = str.maketrans("ıİşŞğĞüÜöÖçÇâîû", "iIsSgGuUoOcCaiu")
_WORD_RE = re.compile(r"[a-z0-9]+")


def fold(text: str) -> str:
    return str(text or "").translate(_FOLD).lower()


def word_pattern(stems: Sequence[str]) -> re.Pattern[str]:
    """Finds words with these beginnings in folded text; "$" marks a whole word."""
    return re.compile(r"\b(?:" + "|".join(re.escape(s[:-1]) + r"\b" if s.endswith("$") else re.escape(s) for s in stems) + ")")


_COMPILED = tuple((tools, word_pattern(stems)) for tools, stems in _GROUPS)
_GROUPED = frozenset(tool for tools, _stems in _GROUPS for tool in tools)
_MISSING = next(pattern for tools, pattern in _COMPILED if tools == ("find_object",))


def sounds_like_a_search(text: str) -> bool:
    """Whether somebody may be looking for something: "gözlüğümü gördün mü", "where is my phone"."""
    return bool(_MISSING.search(fold(text)))


def schema_name(schema: Dict[str, Any]) -> str:
    return str((schema.get("function") or {}).get("name") or "")


def _words(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(fold(text)) if len(w) >= 5}


class ToolPicker:
    """Keeps offering what the last questions needed: "biraz daha" only makes sense with the tools of the
    question before, and a list that rarely changes is one Ollama rarely has to read again.
    """

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        cfg = cfg or {}
        self.enabled = bool(cfg.get("enabled", True))
        self.max_offered = max(len(CORE_TOOLS) + 2, int(cfg.get("max_offered", 12)))
        self._extras: List[str] = []

    def pick(
        self, text: str, schemas: List[Dict[str, Any]], hints: Iterable[str] = (), translation: str = ""
    ) -> List[Dict[str, Any]]:
        """The fixed short list plus what `text`, its `translation` and System 1's `hints` point at."""
        if not self.enabled or len(schemas) <= self.max_offered:
            return schemas
        by_name = {schema_name(s): s for s in schemas}
        core = [by_name[name] for name in CORE_TOOLS if name in by_name]
        room = self.max_offered - len(core) - 1
        wanted = dict.fromkeys([*hints, *self._matches(f"{text} {translation}", by_name)])
        self._keep([n for n in wanted if n in by_name and n not in CORE_TOOLS][:room], room)
        return [*core, FIND_TOOL_SCHEMA, *(by_name[n] for n in self._extras if n in by_name)]

    def _keep(self, wanted: List[str], room: int) -> None:
        """Add `wanted` at the end; the oldest ones nobody asked for now make room."""
        new = [n for n in wanted if n not in self._extras]
        stale = [n for n in self._extras if n not in wanted]
        dropped = stale[: max(0, len(self._extras) + len(new) - room)]
        self._extras = [n for n in self._extras if n not in dropped] + new

    def find(self, need: str, offered: List[Dict[str, Any]], schemas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Add the tools the model asked for; if the wish is not understood, add them all."""
        have = {schema_name(s) for s in offered}
        missing = {schema_name(s): s for s in schemas if schema_name(s) not in have}
        found = [missing[n] for n in self._matches(need, missing)] or list(missing.values())
        if len(found) == len(missing):  # nothing is left to look for
            offered = [schema for schema in offered if schema_name(schema) != FIND_TOOL]
        return [*offered, *found]

    @staticmethod
    def _matches(text: str, by_name: Dict[str, Dict[str, Any]]) -> List[str]:
        """Best tool of every matching group first, then the second ones, and so on."""
        folded = fold(text)
        hits = [(len(pattern.findall(folded)), tools) for tools, pattern in _COMPILED]
        groups = [tools for count, tools in sorted(hits, key=lambda h: -h[0]) if count]
        depth = max((len(tools) for tools in groups), default=0)
        names = [tools[i] for i in range(depth) for tools in groups if i < len(tools)]
        said = _words(text)
        foreign = [
            name for name, schema in by_name.items()
            if name not in _GROUPED and name not in CORE_TOOLS
            and said & _words(f"{name.replace('_', ' ')} {schema['function'].get('description', '')}")
        ]
        return [n for n in dict.fromkeys([*foreign, *names]) if n in by_name]


__all__ = ["CORE_TOOLS", "FIND_TOOL", "FIND_TOOL_SCHEMA", "NOTHING_TO_ADD", "ToolPicker", "fold", "schema_name", "sounds_like_a_search", "word_pattern"]
