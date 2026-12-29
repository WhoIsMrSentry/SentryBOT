"""What the pages Kamera and Hafıza show: read from the running modules whenever an open page asks.

What nobody measures or knows is None or an empty list; the page then says so.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Mapping, Optional

from .stage import MOODS, Robot, _number
from .web_snapshot import safe_call

_NOBODY = {"", "unknown"}
_NEWEST_FACTS = 12
_NEWEST_THINGS = 8
_MOST_PEOPLE = 24


def _name(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text.lower() in _NOBODY else text


# --- the camera ------------------------------------------------------------------------------------------------------


def _in_view(vision: Any) -> List[Dict[str, Any]]:
    """Everybody and everything in the picture; the box in parts of the picture, whatever its size is."""
    if vision is None:
        return []
    from modules.vlm_bridge.services.scene_text import is_person, thing_name

    width, height = getattr(vision, "_last_frame_size", None) or (0, 0)
    found = []
    for one in list(getattr(vision, "latest_results", None) or []):
        box = one.get("bbox") or []
        if len(box) != 4 or not width or not height:
            continue
        found.append({
            "person": is_person(one), "label": thing_name(one.get("label")), "name": _name(one.get("name")),
            "box": [round(min(1.0, max(0.0, value / size)), 4) for value, size in zip(box, (width, height, width, height))],
            "sure": _number(one.get("confidence")), "far_m": _number(one.get("distance_m")) or None,
            "emotion": str(one.get("emotion") or ""), "age": str(one.get("age_range") or ""),
        })
    return found


def _target(chip: Any) -> Optional[Dict[str, Any]]:
    """What the chip in the camera was told to keep an eye on; None without such a camera."""
    if not getattr(chip, "available", False):
        return None
    chosen = safe_call(chip, "tracks", default={}).get("selection") or {}
    from modules.vlm_bridge.services.scene_text import known_things

    names, label = known_things(), str(chosen.get("label") or "")
    return {"name": names.get(label, label), "strategy": chosen.get("strategy"), "known": list(names.items())}


def _screen(display: Any) -> Dict[str, Any]:
    """The robot's own 1280x720 display and the pictures it painted."""
    if display is None:
        return {"on": False, "paints": False, "current": None, "jobs": [], "gallery": []}
    sink, painter = getattr(display, "sink", None), getattr(display, "remote", None)
    frame = safe_call(sink, "current_frame", default=None)
    return {
        "on": bool(getattr(display, "enabled", False)),
        "paints": bool(getattr(painter, "enabled", False) and getattr(painter, "endpoint", "")),
        "current": frame.to_dict() if frame is not None else None,
        "jobs": safe_call(display, "list_jobs", limit=4, default=[]) or [],
        "gallery": safe_call(sink, "list_gallery", limit=12, default=[]) or [],
    }


def camera_page(robot: Robot) -> Dict[str, Any]:
    vision, camera, chip = robot.part("vlm_bridge"), robot.part("camera"), robot.part("imx500_runner")
    state = safe_call(camera, "status", default={}) or {}
    follow = safe_call(vision, "follow_status", default={}) or {}
    return {
        "camera": {
            "there": camera is not None, "sees": bool(getattr(camera, "sees", False)), "runs": bool(state.get("running")),
            "size": state.get("size"), "why": str(getattr(camera, "last_error", "") or ""),
        },
        "in_view": _in_view(vision), "looks_for": robot.looks_for(),
        "follow": {"active": bool(follow.get("active")), "who": _name(follow.get("target"))},
        "chip": _target(chip),
        "faces": list(getattr(getattr(vision, "face_manager", None), "known_face_names", None) or []),
        "screen": _screen(robot.part("display")),
    }


# --- what it remembers -----------------------------------------------------------------------------------------------


def _people(db: Any) -> List[Dict[str, Any]]:
    people = []
    for one in db.persons.list_all()[:_MOST_PEOPLE]:
        name = _name(one.get("display_name"))
        if not name:
            continue
        people.append({
            "name": name, "owner": bool(one.get("is_owner") or one.get("owner_priority")),
            "relationship": str(one.get("relationship") or ""), "seen": int(one.get("seen_count") or 0),
            "trust": _number(one.get("trust_score")), "last_seen": one.get("last_seen_at"),
            "notes": [note["text"] for note in db.moments.list_for_person(one["id"], limit=4)],
        })
    return sorted(people, key=lambda one: (not one["owner"], -one["seen"]))


def _facts(brain: Any) -> List[Dict[str, Any]]:
    found = safe_call(brain, "get_world_memory_recent", None, _NEWEST_FACTS, default={}) or {}
    return [
        {"name": str(one.get("name") or ""), "text": str(one.get("summary") or ""), "kind": str(one.get("kind") or ""),
         "at": one.get("last_seen") or one.get("last_seen_ts")}
        for one in found.get("items") or [] if isinstance(one, dict)
    ]


def _things(db: Any) -> List[Dict[str, Any]]:
    return [
        {"name": one["name"], "place": one["place"], "near": one["near"], "at": one["seen_at"]}
        for one in safe_call(getattr(db, "things", None), "recent", _NEWEST_THINGS, default=[]) or []
    ]


def _places(brain: Any) -> List[Dict[str, Any]]:
    """Resting places and places on the map; `route` tells that the robot knows how to get there."""
    known: Dict[str, Dict[str, Any]] = {}
    safe = (safe_call(brain, "list_safe_places", default={}) or {}).get("places") or []
    mapped = ((safe_call(brain, "get_navigation_topomap", default={}) or {}).get("map") or {}).get("places") or []
    for one, on_map in [*((one, False) for one in safe), *((one, True) for one in mapped)]:
        if not isinstance(one, dict):
            continue
        place = known.setdefault(str(one.get("id")), {
            "id": str(one.get("id")), "name": str(one.get("name") or one.get("id")), "rest": False, "route": False,
            "learned": False, "at": one.get("last_seen"),
        })
        place["rest"] = place["rest"] or not on_map
        place["learned"] = place["learned"] or on_map or bool(one.get("learned"))
        place["route"] = place["route"] or bool(one.get("motion_plan"))
    return list(known.values())


def _rooms(slam: Any) -> Dict[str, Any]:
    names, home_map = getattr(slam, "nodes", None), str(getattr(slam, "map_file", "") or "")
    return {
        "names": sorted(names) if isinstance(names, dict) else [], "here": getattr(slam, "current_location", None),
        "learned": bool(home_map) and os.path.exists(home_map),
    }


def _persona(agent: Any) -> Dict[str, Any]:
    now = safe_call(agent, "get_persona_state", default={}) or {}
    known = safe_call(getattr(agent, "persona_manager", None), "list_personas", default=[]) or []
    return {
        "active": now.get("persona"), "language": now.get("response_language"), "model": now.get("model"),
        "all": [{"id": one.get("id"), "name": one.get("display_name") or one.get("id"), "says": one.get("greeting_tr") or ""}
                for one in known if isinstance(one, dict)],
    }


def _voice(robot: Robot) -> Dict[str, Any]:
    speech, wake, voices = robot.part("speech"), robot.part("wakeword"), robot.part("speaker_id")
    turns = safe_call(speech, "track_status", default={}) or {}
    who = safe_call(voices, "resolve_active_identity", default={}) or {}

    def runs(service: Any) -> Optional[bool]:
        return None if service is None else bool(getattr(service, "listening", False))

    return {
        "speaks": robot.part("speak") is not None, "listens": runs(speech), "wake": runs(wake),
        "wake_words": list((safe_call(wake, "status", default={}) or {}).get("wakewords") or []),
        "turns": bool(turns.get("tracking")) if speech is not None else None,
        "voices": safe_call(voices, "list_profiles", default=[]) or [],
        "here": {"name": _name(who.get("person_id")), "sure": _number(who.get("confidence")), "by": who.get("modalities") or []},
    }


def memory_page(robot: Robot) -> Dict[str, Any]:
    brain, agent, db = robot.brain, robot.part("agent_core"), robot.part("social_db")
    return {
        "people": [] if db is None else _people(db), "things": _things(db), "facts": _facts(brain),
        "places": _places(brain), "rooms": _rooms(getattr(agent, "slam", None)),
        "persona": _persona(agent), "voice": _voice(robot),
    }


# --- its face --------------------------------------------------------------------------------------------------------

_MOVES = (
    ("nod", "evet"), ("refuse", "hayır"), ("laugh", "gül"), ("double_blink", "kırp"), ("wink_left", "soldakini kırp"),
    ("wink_right", "sağdakini kırp"), ("roll", "gözünü devir"), ("cross_eyes", "şaşı bak"), ("scan", "etrafa bak"),
    ("shiver", "titre"),
)


def face_page(robot: Robot) -> Dict[str, Any]:
    """What a person can choose for the lights and the eyes; a face has a small picture of itself."""
    if robot.part("oled_faces") is None:
        faces: List[Dict[str, Any]] = []
    else:
        from modules.visual_output.oled_faces.services.face_pictures import mood_pictures

        faces = [{**one, "title": MOODS.get(one["name"], one["name"])} for one in mood_pictures()]
    return {
        "lights": robot.part("neopixel") is not None, "faces": faces,
        "moves": [{"name": name, "title": title} for name, title in _MOVES] if faces else [],
    }


PAGES: Mapping[str, Callable[[Robot], Dict[str, Any]]] = {"kamera": camera_page, "hafiza": memory_page, "yuz": face_page}

__all__ = ["PAGES", "camera_page", "face_page", "memory_page"]
