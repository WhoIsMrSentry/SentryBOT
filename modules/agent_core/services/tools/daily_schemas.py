from __future__ import annotations

from typing import Any, Dict, List


def _tool(name: str, description: str, properties: Dict[str, Any], required: List[str]) -> Dict[str, Any]:
    parameters = {"type": "object", "properties": properties, "required": required}
    return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}


def get_daily_tool_definitions() -> List[Dict[str, Any]]:
    """What people ask a robot at home every day: its volume, the weather, and to forget something."""
    return [
        _tool(
            "set_volume",
            "Make your own voice louder or quieter ('sesini kıs', 'daha yüksek sesle konuş'). It stays like that. "
            "Give `change` or `percent`.",
            {
                "change": {"type": "string", "enum": ["louder", "quieter", "loudest", "quietest", "normal"]},
                "percent": {"type": "number", "description": "Only when the person says a number; 100 is normal"},
            },
            [],
        ),
        _tool(
            "get_weather",
            "Weather now and forecast for the next days: temperature, rain, snow, wind. Use this for every question about "
            "the weather, clothes or an umbrella, not web_search.",
            {
                "place": {"type": "string", "description": "City or district. Empty: where the person lives"},
                "is_home": {
                    "type": "boolean",
                    "description": "true only when the person has just said that they live in `place`; it is kept for later",
                },
            },
            [],
        ),
        _tool(
            "forget_fact",
            "Delete something from your memory for good, when the person asks you to forget it ('kahve sevdiğimi unut', "
            "'bunu unut', 'forget that'). Without this call nothing is forgotten.",
            {
                "about": {
                    "type": "string",
                    "description": "The subject in a few words, as it was told ('kahve', 'kardeşimin adı'), not a whole sentence. For 'bunu unut' take it from the talk.",
                },
                "which": {"type": "string", "description": "Only when several notes fitted: the id of the right one, or 'all'"},
            },
            ["about"],
        ),
    ]


__all__ = ["get_daily_tool_definitions"]
