"""Time, weather, reminders, lights, head, dance and volume without the language model.

The model runs on another computer. When that is off, the robot does the simple things by itself, says honestly when one
of them did not work, and never promises to do something later. The sentences are in config/basic_commands.yml.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml

from modules.common.spoken_numbers import all_digits

from .spoken_time import read as read_time
from .spoken_watch import read as read_watch
from .system1_embed import extract_action_slots
from .system1_rules import is_negated_command
from .tool_picker import fold
from .tool_progress import tool_result_succeeded
from .weather import Day, NoHome, sky

logger = logging.getLogger("agent.basic_commands")
_FILE = Path(__file__).resolve().parents[1] / "config" / "basic_commands.yml"
_MOST_WORDS = 16  # a longer sentence is a story, not an order
_ALARM = r"(?:hatirlatma|alarm|zamanlayici|kronometre|calar saat)"
_CANCEL = re.compile(rf"{_ALARM}\w*\b.*\b(?:iptal|sil|kaldir|kapat)\b(?! etme)|^iptal et$|\bcancel\b.*(?:reminder|alarm|timer)")
_ALL_OF_THEM = re.compile(rf"\b(?:hepsini|tumunu|butun|tum|all|every)\b|\b{_ALARM}l[ae]r|\b(?:reminder|alarm|timer)s\b")
_ORDER_WORDS = re.compile(rf"\b(?:{_ALARM}|iptal|et|eder|misin|lutfen|sil|kaldir|kapat|cancel|the|my|for|reminder|timer)\w*")
_LATER = re.compile(r"\b(?:yarin|sonra|birazdan|her (?:gun|sabah|aksam|gece)|tomorrow|later|every)\b")
_NOW = ("tool", "percent", "lights")  # these cannot be put off: "yarın ışıkları aç" is not for them
_MAY_BE_NEGATED = ("remind", "stop_telling")
# "Biri gelince ışığı yak": what may be done later, when perhaps nobody is looking. The wheels are not among it.
_ASKS = ("weather", "time", "date", "battery")
_NEVER_LATER = ("move_body",)
_AND = " ve "
_STOP_WORDS = re.compile(
    r"\b(?:artik|bana|haber|verme\w*|birak\w*|kes|gerek|yok|gelince|gelirse|geldiginde|nobet\w*|bekcilik\w*|lutfen|stop|telling|watching|warning|me|when|if|comes?|for)\b"
)
# "Ankara'da", "Paris'e", "İzmir'in"; without the apostrophe only "Ankarada", because "bugün" and "yarın" end like "İzmirin"
_NAMED_PLACE = re.compile(
    r"(?:(?P<before>\w+) )?(?:(?P<sure>\w+)['’](?:[dt][ae]|[yn]?[ae]|[nd]?[iu]n)|(?P<maybe>\w{3,}?)[dt][ae])\b"
    r"|\bin (?P<english>(?!the\b|an?\b|\d|one|two|three)\w+(?: (?!today|tomorrow|now|right|on|at|this|next)\w+)?)"
)
_NO_PLACE = re.compile(
    r"^(?:disari|hava|yagmur|soguk|sicak|semsiye|evi?m?|bura|ora|sura|nere|gun|haf(?:ta)?|saat|sokak|bahce|balkon|okul|sabah|aksam"
    r"|gece|ogle|bugun|yarin|peki|acaba|sence|bana|soyle|ya|ve|simdi|su|an|bu|" + "|".join(["pazartesi", "sali", "carsamba", "persembe", "cuma", "cumartesi", "pazar"]) + r")$"
)
_WET_TR, _WET_EN = ", yağış ihtimali yüzde {:.0f}", ", {:.0f} percent chance of rain"


@lru_cache(maxsize=1)
def _sentences() -> Dict[str, Any]:
    return yaml.safe_load(_FILE.read_text(encoding="utf-8"))


class _DidNotWork(Exception):
    """Carries the sentence that says why; empty: the one of the command."""


class BasicCommands:
    def __init__(self, tools: Any, data: Optional[Dict[str, Any]] = None, clock: Callable[[], datetime] = datetime.now) -> None:
        self.tools = tools
        self.data = data or _sentences()
        self._clock = clock
        self._rules = [(re.compile(rule["find"]), rule) for rule in self.data["commands"]]
        self._done: List[Dict[str, Any]] = []

    def answer(self, sentence: str, language: str) -> Optional[Dict[str, Any]]:
        """What to say and what was done, or None when the sentence is no order that works without the model."""
        words, text = _read(sentence)
        lang = "en" if str(language).startswith("en") else "tr"
        if not text or len(text.split()) > _MOST_WORDS:
            return None
        self._done = []
        if _CANCEL.search(text):
            return self._reply(self._cancel(text, lang))
        for find, rule in self._rules:
            match = find.search(text)
            if match is None:
                continue
            if rule["do"] not in _MAY_BE_NEGATED and is_negated_command(sentence) or rule["do"] in _NOW and self._is_for_later(words, text):
                return None
            try:
                values = getattr(self, f"_{rule['do']}")(rule, match, words, lang) or {}
                return self._reply(str(values.pop("say", None) or rule[lang]).format(**values))
            except _DidNotWork as why:
                return {**self._reply(str(why) or {**self.data["failed"], **rule.get("failed", {})}[lang]), "ok": False}
        return None

    def can_wait(self, orders: str) -> bool:
        """Whether the robot can do this by itself later: "ışığı yak", "sola bak ve dans et"."""
        return all(map(self._can_wait, orders.split(_AND)))

    def is_standing_order(self, sentence: str) -> bool:
        """ "Ayşe gelince ışığı yak", understood for sure. The model does it as well, but slower, and then says anything."""
        words, _ = _read(sentence)
        return bool((read_watch(words, self.can_wait) or {}).get("do"))

    def _can_wait(self, order: str) -> bool:
        words, text = _read(order)
        rule = next((rule for find, rule in self._rules if find.search(text)), None)
        if rule is None or is_negated_command(order) or self._is_for_later(words, text):
            return False
        if rule["do"] == "lights":
            return extract_action_slots(words, "neopixel") is not None
        return rule["do"] in (*_NOW, *_ASKS) and rule.get("tool") not in _NEVER_LATER

    def carry_out(self, orders: str, language: str) -> Tuple[bool, str]:
        """Do them one after the other. What was asked for is told ("hava durumunu söyle"), a deed shows itself."""
        told, worked = [], True
        for order in orders.split(_AND):
            done = self.answer(order, language) if self._can_wait(order) else None
            worked = worked and done is not None and done.get("ok", True)
            if done is not None and (not done.get("ok", True) or not done["actions"]):
                told.append(done["text"])
        return worked, " ".join(told)

    def look_up(self, sentence: str, language: str) -> str:
        """The answer when a kept sentence asks for the weather, the time or the battery; empty when it does not."""
        done = self.answer(sentence, language) if re.search(self.data["asks"], fold(sentence)) else None
        return done["text"] if done else ""

    def _is_for_later(self, words: str, text: str) -> bool:
        return bool(_LATER.search(text) or read_time(words, self._clock()))

    def _reply(self, text: str) -> Dict[str, Any]:
        return {"text": text, "actions": self._done}

    def _use(self, tool: str, **args: Any) -> str:
        said = self.tools.execute(tool, args)
        self._done.append({"tool": tool, "args": args, "result": said})
        if not tool_result_succeeded(tool, str(said)):
            logger.warning("Without the model: %s did not work: %s", tool, said)
            raise _DidNotWork()
        return str(said)

    # one function for each `do`; they return the values of the sentence, or a sentence of their own as `say`

    def _say(self, *_: Any) -> None:
        return None

    def _tool(self, rule: Dict[str, Any], *_: Any) -> None:
        self._use(rule["tool"], **rule["args"])

    def _percent(self, _rule: Any, match: "re.Match[str]", *_: Any) -> Dict[str, Any]:
        said = re.search(r"(\d+)%", self._use("set_volume", percent=int(match["number"])))
        return {"number": said[1] if said else match["number"]}  # there are limits

    def _lights(self, rule: Dict[str, Any], _match: Any, words: str, lang: str) -> Dict[str, Any]:
        wanted = extract_action_slots(words, "neopixel")
        if wanted is None:
            raise _DidNotWork()
        self._use("set_lights", color=wanted["color"], effect=wanted["effect"])
        if wanted["color"] == "off":
            return {"say": rule["dark"][lang]}
        return {"color": self.data["colors"].get(wanted["color"], wanted["color"]) if lang == "tr" else wanted["color"]}

    def _time(self, *_: Any) -> Dict[str, Any]:
        return {"clock": f"{self._clock():%H:%M}"}

    def _date(self, *_: Any) -> Dict[str, Any]:
        now = self._clock()
        month, weekday = self.data["months"][now.month - 1], self.data["weekdays"][now.weekday()]
        return {"day": now.day, "month": month, "weekday": weekday, "english": f"{now:%A, %B} {now.day}"}

    def _battery(self, _rule: Any, _match: Any, _words: str, lang: str) -> Dict[str, Any]:
        state = self.tools.world_state.get_state()
        level = state.get("battery_percent")
        if level is None and state.get("power_source") == "adapter":
            return {"say": "I am plugged in, I do not need my battery now." if lang == "en" else "Şu an prize takılıyım, pili kullanmıyorum."}
        if level is None:
            raise _DidNotWork({"tr": "Pilimin ne kadar dolu olduğunu bilmiyorum.", "en": "I do not know how full my battery is."}[lang])
        return {"number": f"{float(level):.0f}"}

    def _remind(self, _rule: Any, _match: Any, words: str, lang: str) -> Dict[str, Any]:
        wanted = read_time(words, self._clock())
        if wanted is None:
            raise _DidNotWork()
        self._use("set_reminder", **wanted.arguments)
        what = wanted.arguments["text"]
        return {"when": wanted.when_en if lang == "en" else wanted.when_tr, "what": f", “{what}”" if what else ""}

    def _reminders(self, rule: Dict[str, Any], _match: Any, _words: str, lang: str) -> Dict[str, Any]:
        nameless = "timer" if lang == "en" else "zamanlayıcı"
        known = [f"{one.get('text') or nameless}, {self._moment(one, lang)}" for one in self.tools.known_reminders()]
        for one in self.tools.known_watches():
            known.append(rule["then_do" if one.get("do") else "then_tell"][lang].format(when=self._when(one, lang), do=one.get("do")))
        return {"list": "; ".join(known)} if known else {"say": rule["none"][lang]}

    def _when(self, one: Dict[str, Any], lang: str, to_whom: str = "") -> str:
        """The event of a standing task in words; to the person who asked it is "sen gelince"."""
        everybody = one["event"] == "leaves" and one["who"] == "anyone"
        who = "me" if to_whom and one["who"] == to_whom else "everybody" if everybody else one["who"]
        named = self.data["who"].get(who, {}).get(lang, one["who"])
        return str(self.data["when"][one["event"]][lang].format(who=named, percent=f"{one['percent']:.0f}"))

    def _tell_when(self, rule: Dict[str, Any], _match: Any, words: str, lang: str) -> Dict[str, Any]:
        wanted = read_watch(words, self.can_wait)
        if wanted is None:
            raise _DidNotWork()
        try:
            said = self._use("tell_when", **{name: value for name, value in wanted.items() if name != "tell"})  # it reads that itself
        except _DidNotWork:
            if "does not know the face" not in str(self._done[-1]["result"]):
                raise
            raise _DidNotWork(rule["no_face"][lang].format(who=wanted["who"])) from None
        but = rule["camera_off"][lang] if "camera is off" in said else rule["here_now"][lang] if "is here now" in said else ""
        if not wanted.get("do"):
            return {"but": but}
        one = next(one for one in self.tools.known_watches() if (one["event"], one["do"]) == (wanted["event"], wanted["do"]))
        every = rule["every"][lang] if one["every_time"] else ""
        return {"say": rule["done_then"][lang].format(when=self._when(one, lang, one["by"]), every=every, but=but)}

    def _stop_telling(self, rule: Dict[str, Any], _match: Any, words: str, lang: str) -> Dict[str, Any]:
        which = " ".join(_STOP_WORDS.sub(" ", fold(words)).split())
        worked = self._use("stop_telling", which=which or "all").startswith("Cancelled")
        return {} if worked else {"say": rule["none"][lang]}

    def _moment(self, one: Dict[str, Any], lang: str) -> str:
        moment = datetime.strptime(one["when"], "%Y-%m-%d %H:%M")
        ahead = (moment.date() - self._clock().date()).days
        near = {"tr": ("bugün", "yarın"), "en": ("today", "tomorrow")}[lang]
        often = {"tr": "her gün", "en": "every day"}[lang]
        return f"{often if one.get('every_day') else near[ahead] if ahead in (0, 1) else f'{moment:%d.%m}'} {moment:%H:%M}"

    def _cancel(self, text: str, lang: str) -> str:
        which = "all" if _ALL_OF_THEM.search(text) else " ".join(_ORDER_WORDS.sub(" ", text).split())
        try:
            worked = self._use("cancel_reminder", which=which).startswith("Cancelled")
        except _DidNotWork:
            worked = False
        if worked:
            return "Cancelled." if lang == "en" else "İptal ettim."
        return "I could not find which one to cancel." if lang == "en" else "Hangisini iptal edeceğimi bulamadım."

    def _live_in(self, _rule: Any, match: "re.Match[str]", words: str, lang: str) -> Dict[str, Any]:
        group = "place" if match["place"] else "city"
        return {"place": self._ask_weather(lambda: self.tools.weather.live_in(words[match.start(group):match.end(group)]), lang)}

    def _weather(self, _rule: Any, _match: Any, words: str, lang: str) -> Dict[str, Any]:
        text = fold(words)
        found = self._ask_weather(lambda: self.tools.weather.forecast(_place(words, text)), lang)
        day = _day_meant(text, found.days, self.data["weekdays"])
        if day is None:
            raise _DidNotWork("I have no forecast for that day yet." if lang == "en" else "O gün için henüz tahminim yok.")
        wet = "" if day.wet is None else (_WET_EN if lang == "en" else _WET_TR).format(day.wet)
        low, high = round(day.low), round(day.high)
        if day is found.days[0]:
            return {"place": found.place, "now": round(found.temperature), "sky": sky(found.code, lang), "low": low, "high": high, "wet": wet}
        if lang == "en":
            return {"say": f"{found.place}, {day.date:%A}: {sky(day.code, lang)}, {low} to {high} degrees{wet}."}
        name = "yarın" if day is found.days[1] else self.data["weekdays"][day.date.weekday()]
        return {"say": f"{found.place}, {name}: {sky(day.code, lang)}, {low} ile {high} derece arası{wet}."}

    @staticmethod
    def _ask_weather(ask: Callable[[], Any], lang: str) -> Any:
        try:
            return ask()
        except NoHome:
            tr, en = "Nerede yaşadığını bilmiyorum. “Ankara'da yaşıyorum” der gibi şehrini söyle, aklımda tutayım.", "I do not know where you live. Tell me your city, like “I live in Ankara”."
        except LookupError:
            tr, en = "Böyle bir yer bulamadım.", "I could not find that place."
        except Exception as exc:
            logger.warning("Without the model: no forecast: %s", exc)
            tr, en = "İnternete de ulaşamıyorum, hava durumuna bakamadım.", "I cannot reach the internet either, so I have no forecast."
        raise _DidNotWork(en if lang == "en" else tr)


def _read(sentence: str) -> Tuple[str, str]:
    """The sentence with digits, and the same without capitals and Turkish letters."""
    words = all_digits(" ".join(str(sentence or "").split())).strip(" .!?")
    return words, fold(words)


def _place(words: str, text: str) -> str:
    """ "Ankara'da yarın hava nasıl" -> "Ankara"; empty: at home."""
    for match in _NAMED_PLACE.finditer(text):
        group = match.lastgroup or ""
        if group == "english":
            return words[match.start(group):match.end(group)]
        if not _NO_PLACE.match(match[group]):
            two_words = match["before"] and words[match.start("before")].isupper() and not _NO_PLACE.match(match["before"])
            return words[match.start("before" if two_words else group):match.end(group)]
    return ""


def _day_meant(text: str, days: Any, weekdays: List[str]) -> Optional[Day]:
    """None: that day is further away than the forecast."""
    if re.search(r"\byarin\b|\btomorrow\b", text):
        return days[1]
    names = [name for name in map(fold, weekdays) if re.search(rf"\b{name}\b", text)]
    if names:
        return next((day for day in days if fold(weekdays[day.date.weekday()]) == names[0]), None)
    if re.search(r"hafta sonu|weekend", text):
        return next((day for day in days if day.date.weekday() == 5), days[0])
    return next((day for day in days if f"{day.date:%A}".lower() in text), days[0])


__all__ = ["BasicCommands"]
