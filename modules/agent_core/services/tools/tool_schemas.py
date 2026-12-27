from __future__ import annotations

from typing import Any, Dict, List

from .daily_schemas import get_daily_tool_definitions
from .display_schemas import get_display_tool_definitions
from .hardware_schemas import get_hardware_tool_definitions
from .perception_schemas import get_perception_tool_definitions
from .persona_schemas import get_persona_tool_definitions
from .reminder_schemas import get_reminder_tool_definitions
from .web_schemas import get_web_tool_definitions


def get_all_tool_definitions() -> List[Dict[str, Any]]:
    """Returns safe tool schema specifications for Ollama / LLM function calling.

    Hardware schemas are selected through a safe allow-list. Physical movement and hazardous outputs must go through safety-reviewed action paths.
    """
    hw = get_hardware_tool_definitions()
    display = get_display_tool_definitions()
    perception = get_perception_tool_definitions()
    web = get_web_tool_definitions()
    persona = get_persona_tool_definitions()
    reminders = get_reminder_tool_definitions()
    daily = get_daily_tool_definitions()
    ordered_names = [
        "move_head",
        "robot_posture",
        "move_body",
        "control_laser",
        "move_ears",
        "play_buzzer",
        "play_sound",
        "set_lights",
        "oled_face",
        "generate_display_image",
        "get_display_status",
        "set_emotion",
        "play_animation",
        "interaction_event",
        "search_memory",
        "remember_fact",
        "forget_fact",
        "search_social_memory",
        "set_reminder",
        "list_reminders",
        "cancel_reminder",
        "tell_when",
        "stop_telling",
        "get_weather",
        "set_volume",
        "get_vision",
        "get_sensor_data",
        "get_location",
        "pathfind",
        "update_location",
        "connect_locations",
        "list_locations",
        "get_visual_context",
        "describe_scene",
        "remember_person",
        "update_person_relationship",
        "find_object",
        "ask_vlm_about_scene",
        "focus_person",
        "start_owner_follow",
        "stop_follow",
        "read_text_ocr",
        "register_face",
        "speak",
        "queue_action",
        "get_action_status",
        "cancel_action",
        "express_emotion",
        "print_to_lcd",
        "get_last_rfid",
        "web_search",
        "fetch_webpage",
        "set_persona",
        "list_personas",
        "search_persona_knowledge",
    ]
    lookup: Dict[str, Dict[str, Any]] = {}
    for item in hw + display + perception + web + persona + reminders + daily:
        name = item.get("function", {}).get("name")
        if name:
            lookup[name] = item
    return [lookup[name] for name in ordered_names if name in lookup]
