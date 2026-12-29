"""The robot may not say that it did something when it did nothing.

Asked to "close the system", it called no tool but showed a calm face, and said "I am closing the system now". Such a
sentence is held back, and the model is told once that nothing has happened. A tool that failed counts as nothing, and
"I will remind you", "I will tell you when somebody comes", "I noted it" and "I am dancing" need the tool that really does it.
"""
from __future__ import annotations

import re
from typing import Any, FrozenSet, Iterable, Mapping, Pattern, Tuple

from .introductions import asks_to_be_saved
from .tool_progress import tool_result_succeeded
from .written_calls import FEELING_TOOL

_I_DO = r"(?:[ıiuü]yor(?:um|uz)|[td][ıiuü](?:m|k)|[ae]c[ae][ğk][ıi][mz])"
_THINGS = (
    r"(?:ışı[ğk]|lamba|led|neopixel|lazer|sistem|kendim|robot|yazılım|program|kamera|ekran|başım|kafam|kula[ğk]|"
    r"müzi[ğk]|sesim|melodi|şarkı|foto)\w*"
)
_DEEDS = r"(?:kapat|aç|yak|söndür|değiştir|ayarl[ıa]?|çevir|kaldır|indir|başlat|durdur|çek|kur|çal)"
_EN_DEEDS = r"(?:clos|shut|turn|switch|power|dim|start|stopp?|mov|follow|search|look|tak|took|set)"
_EN_THINGS = (
    r"(?:system|myself|down|off|lights?|leds?|lasers?|camera|screen|head|ears?|music|photo|picture|web|internet|online)"
)
_EN_I_DO = r"\bi(?:['’](?:m|ve|ll)|\s+(?:am|have|will))?\s+(?:(?:now|just|already)\s+)*"


def _any_of(*patterns: str) -> Pattern[str]:
    return re.compile("|".join(f"(?:{pattern})" for pattern in patterns))


# "I have no record of that" is only true after a look; the note often stands in the question itself.
_HAS_LOOKED = frozenset({"search_memory", "search_social_memory", "search_persona_knowledge", "find_object", "list_reminders", "web_search"})
# What the robot says it does, and the tools that do it; without names any tool will do.
_CLAIMS: Tuple[Tuple[Pattern[str], FrozenSet[str]], ...] = (
    (
        _any_of(
            rf"\b(?:hatırlat[ım]|alarm|zamanlayıcı)\w*\s+(?:\w+\s+){{0,3}}"
            rf"(?:kur|ayarl[ıa]?|ekl[ei]?|oluştur|koy|sil|kaldır|iptal\s+e[td]){_I_DO}\b",
            rf"\b(?:hatırlat|uyandır)(?:{_I_DO}|[ıi]r[ıi]m)\b",
            rf"{_EN_I_DO}(?:remind|wak)\w*\s+you\b",
            rf"{_EN_I_DO}(?:set|add|creat|cancel|delet)\w*\b.*\b(?:reminder|timer|alarm)s?\b",
        ),
        frozenset({"set_reminder", "list_reminders", "cancel_reminder"}),
    ),
    (
        _any_of(
            rf"\bhaber\s+ver(?:{_I_DO}|[ıi]r[ıi]m)\b",
            rf"\b(?:gel|gir|gid|git|gör|çık)\w*(?:[sş][ea]|[ıiuü]nc[ea]|[dt][ıiuü]ğ[ıiuü](?:m|n)d[ea])\b.*\b(?:söyle|uyar|bildir|seslen|yap|e[td]|{_DEEDS})y?(?:{_I_DO}|(?:[ıiuüea]?r)[ıiuü]m)\b",
            r"\bi(?:['’]ll|\s+will|['’]m\s+going\s+to)\s+(?:let|tell|warn|alert|notify)\s+you\s+(?:know\s+)?(?:when|if|as\s+soon|once)\b",
        ),
        frozenset({"tell_when", "set_reminder", "list_reminders", "stop_telling"}),
    ),
    (
        _any_of(
            rf"\b(?:uyarı|takip|takib|nöbet|görev|bekle|haber\s+verme)\w*\s+(?:\w+\s+){{0,2}}(?:durdur|iptal\s+e[td]|sil|kaldır|bırak|kes){_I_DO}\b",
            r"\b(?:artık\s+)?(?:sana\s+)?haber\s+verme(?:yeceğim|m|yece[ğk]im)\b",
            r"\bi(?:['’]ll|\s+will)\s+(?:not\s+|no\s+longer\s+|stop\s+)(?:let|tell|warn|alert|watch)\w*\b",
        ),
        frozenset({"stop_telling", "cancel_reminder", "stop_follow", "cancel_action"}),
    ),
    (
        _any_of(
            r"\bkimse\s+(?:gelmedi|uğramadı)\b", r"\bgelen\s+(?:olmadı|yok)\b",
            r"\b(?:takip\s+etti|bekledi|izledi)[ğk]im\s+(?:\w+\s+){0,3}yok\b",
            r"\b(?:nobody|no\s+one)\s+(?:has\s+)?(?:came|come|stopped\s+by)\b",
        ),
        frozenset({"list_reminders"}),  # knows who came, and what the robot watches for if anything
    ),
    (
        _any_of(
            rf"\bnot\s+(?:e[td]|al){_I_DO}\b",
            rf"\b(?:aklım|hafızam)\w*\s+(?:\w+\s+)?(?:tut|yaz|al|ekl[ei]?|kayde[td]){_I_DO}\b",
            r"\bunutmayaca[ğk][ıi][mz]\b",
            r"\bi(?:['’]ve|\s+have)?\s+(?:now\s+|just\s+)?(?:noted|saved|stored)\b",
            r"\bi(?:['’]ll|\s+will)\s+(?:always\s+)?(?:remember|keep\s+(?:that|it|this)\s+in\s+mind)\b",
        ),
        frozenset({
            "remember_fact", "remember_person", "update_person_relationship", "register_face", "update_location",
            "connect_locations", "set_reminder",
        }),
    ),
    (
        _any_of(
            rf"\b(?:dans|numara|gösteri|animasyon|takla)\w*\s+(?:\w+\s+){{0,2}}"
            rf"(?:e[td]|yap|göster|başl[ıa]?|oyna?|at){_I_DO}\b",
            rf"{_EN_I_DO}(?:danc|(?:do|perform)\w*\s+(?:a|my)\s+(?:\w+\s+)?(?:dance|trick))",
        ),
        frozenset({"play_animation", "queue_action"}),
    ),
    (
        _any_of(
            rf"\bses(?:im\w*|\s+(?:düzey|seviye)\w*)\s+(?:\w+\s+){{0,3}}(?:kıs|aç|yükselt|düşür|azalt|art[ıt]*r|ayarl[ıa]?){_I_DO}\b",
            rf"{_EN_I_DO}(?:turn|lower|rais|increas|decreas)\w*\b.*\b(?:volume|my\s+voice)\b",
        ),
        frozenset({"set_volume"}),
    ),
    (
        _any_of(
            rf"\b(?:hafıza|akl|bellek|belle[ğg]|kayıt)\w*\s+(?:\w+\s+){{0,3}}(?:sil|çıkar|kaldır){_I_DO}\b",
            r"(?<!m[ea]y[iı] )\bunut(?:tum|uyorum|acağım)\b",
            rf"\b(?:not|bilgi|kayıt|kayd)\w*\s+(?:\w+\s+){{0,2}}sil{_I_DO}\b",
            rf"{_EN_I_DO}(?:forgotten|forgetting|forget|delet\w*|eras\w*)\s+(?:it|that|this|everything|your)\b",
        ),
        frozenset({"forget_fact"}),
    ),
    (
        re.compile(r"\bhava\w*\s+(?:\w+\s+){0,5}(?:eksi\s+)?-?\d+\s*(?:°|derece)|\bit(?:['’]s| is)\s+-?\d+\s*(?:°|degrees)"),
        frozenset({"get_weather", "web_search", "fetch_webpage", "get_sensor_data", "search_memory"}),
    ),
    (
        _any_of(
            r"\b(?:kayd[ıi]m|kay[ıi]t|bilgim|bilgi)\s+(?:\w+\s+)?yok\b", r"\bhat[ıi]rla(?:m[ıi]yorum|yam[ıi]yorum|yamad[ıi]m|mad[ıi]m)\b",
            r"\bi\s+(?:do\s+not|don['’]?t|can\s*not|can['’]?t)\s+(?:remember|recall)\b", r"\bi\s+(?:have|find)\s+no\s+(?:record|note|memory)\b",
        ),
        _HAS_LOOKED,
    ),
    *((re.compile(pattern), frozenset()) for pattern in (
        rf"\b{_THINGS}\s+(?:\w+\s+){{0,3}}{_DEEDS}{_I_DO}\b",
        rf"\b(?:kapan|(?:ileri|geri)\s+gid|(?:sağa|sola)\s+dön|takip\s+ed|araştır|ara(?:ma|ştırma)\s+yap){_I_DO}\b",
        rf"\b(?:ışı[ğk]|lamba|led|neopixel)\w*\s+(?:\w+\s+){{0,4}}yap{_I_DO}\b",
        rf"\bmod(?:un)?a\s+(?:al|geç|gir){_I_DO}\b",
        r"\bi(?:['’](?:m|ll)|\s+(?:am|will))\s+(?:now\s+)?(?:enter|go)(?:ing)?\b.*\b(?:mode|standby|sleep)\b",
        rf"\bi(?:['’](?:m|ve|ll)|\s+(?:am|have|will))?\s+(?:(?:now|just|already)\s+)*{_EN_DEEDS}\w*\b.*\b{_EN_THINGS}\b",
        rf"^\W*(?:(?:okay|ok|sure|alright|yes)\W+)?(?:clos|shutt|turn|switch|power)ing\b.*\b{_EN_THINGS}\b",
        rf"\bkayde[td]{_I_DO}\b",
    )),
)
# "Seni hatırladım" is an answer to "beni tanıdın mı", but after "beni hatırla, ben Can" it says that Can was saved.
_KNOWS_THEM: Tuple[Tuple[Pattern[str], FrozenSet[str]], ...] = ((
    re.compile(rf"\b(?:hatırl[ıa]?|tanı?)y?{_I_DO}\b|\bi(?:['’]ll|\s+will)?\s+(?:now\s+)?(?:know|remember)\b"),
    frozenset({"remember_person", "register_face", "update_person_relationship"}),
),)
# "Sola bakıyorum" also answers "nereye bakıyorsun", but after "sola bak" it says that the head has moved.
_SAID_LOOK = re.compile(r"\b(?:bak(?:sana|ar\s+mısın|abilir\s+misin)?|çevir|look|turn)\b")
_LOOKS_THERE: Tuple[Tuple[Pattern[str], FrozenSet[str]], ...] = ((
    _any_of(
        rf"\b(?:sol|sağ|yukarı|aşağı|ön|ileri|karşı|düz|tavan|yer|taraf)\w*\s+(?:doğru\s+)?bak{_I_DO}\b",
        rf"{_EN_I_DO}look\w*\s+(?:to\s+)?(?:the\s+|your\s+|my\s+)?(?:left|right|up|down|straight|ahead)\b",
    ),
    frozenset({"move_head", "focus_person", "play_animation", "queue_action"}),
),)
_SENTENCE = re.compile(r"[^.!?…\n]+[.!?…]*[\"”»]?")
# "Temel doktora gitmiş, 'her şeyi unutuyorum' demiş" is no promise: the robot tells what somebody else says.
_QUOTED = re.compile(r"[\"“„«][^\"“”„«»]*[\"”»]")
_QUOTE_BEGINS, _QUOTE_ENDS = re.compile(r"(?:^|\s)[\"“„«].*"), re.compile(r".*[\"”»]")  # the rest is in another sentence
_WANTS_A_TALE = re.compile(r"\b(?:fıkra|fikra|şaka|saka|espri|hikaye|hikâye|öykü|masal|şiir|joke|story|tale|poem)")


def _lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı" if re.search(r"[çğışöüÇĞİŞÖÜ]", text) else "i").lower()


def _own_words(sentence: str) -> str:
    return _lower(_QUOTE_ENDS.sub(" ", _QUOTE_BEGINS.sub(" ", _QUOTED.sub(" ", sentence))))


def _worked(item: Mapping[str, Any]) -> bool:
    result = item.get("result")
    said = result.get("raw", result) if isinstance(result, Mapping) else result
    return tool_result_succeeded("", str(said)[:120])  # further on it is what a page or a person said


def _broken(answer: Any, used: Iterable[Mapping[str, Any]], asked: str) -> Tuple[str, FrozenSet[str]]:
    """The first sentence that is not true, and the tools that would have made it true (none: any tool)."""
    if _WANTS_A_TALE.search(_lower(asked)):
        return "", frozenset()
    done = {item["tool"] for item in used if item.get("tool") not in (None, FEELING_TOOL) and _worked(item)}
    claims = _CLAIMS + (_KNOWS_THEM if asks_to_be_saved(asked) else ())
    claims += _LOOKS_THERE if _SAID_LOOK.search(_lower(asked)) else ()
    for sentence in _SENTENCE.findall(str(answer or "")):
        if sentence.endswith("?"):
            continue
        own_words = _own_words(sentence)
        for claim, tools in claims:
            if claim.search(own_words) and not (done & tools if tools else done):
                return sentence.strip(), tools
    return "", frozenset()


def empty_promise(answer: Any, used: Iterable[Mapping[str, Any]], asked: str = "") -> str:
    """The first sentence that says "I did it" although no tool that does it has worked; otherwise nothing.

    ``asked`` is what the person said."""
    return _broken(answer, used, asked)[0]


def correction(promise: str, used: Iterable[Mapping[str, Any]] = (), asked: str = "") -> str:
    tools = _broken(promise, used, asked)[1]
    tried = [item for item in used if item.get("tool") != FEELING_TOOL and (not tools or item.get("tool") in tools)]
    failed = [f"{item['tool']}: {str(item.get('result'))[:200]}" for item in tried if not _worked(item)]
    if failed:
        return (
            f'[CHECK] You said "{promise}", but that did not work ({failed[-1]}). Tell the person in one or two sentences, '
            "in their language, what did not work and why. Do not mention this check."
        )
    if tools == _HAS_LOOKED:
        return (
            f'[CHECK] You said "{promise}", but you have not looked. Read your notes and the talk above once more, call '
            "search_memory with the words of the question, and then answer it. Do not mention this check."
        )
    if asks_to_be_saved(asked):
        return (
            f'[CHECK] You said "{promise}", but nobody was saved yet. Call remember_person now with the name they said. If they '
            "did not say a name, ask for it in one short sentence, in their language. Do not mention this check."
        )
    return (
        f'[CHECK] You said "{promise}", but you did not call the tool that does it, so nothing happened. If one of your '
        "tools does it, call it now. If none does, tell the person in one or two sentences, in their language, that you did "
        'not do it. You cannot turn yourself off: for that the person has to say "sistemi kapat" ("shut down") and then '
        "yes. Do not mention this check."
    )


__all__ = ["correction", "empty_promise"]
