from __future__ import annotations

from typing import Any, Dict, List


def get_reminder_tool_definitions() -> List[Dict[str, Any]]:
    """Reminders, alarms, timers and standing tasks."""
    return [
        {
            "type": "function",
            "function": {
                "name": "set_reminder",
                "description": (
                    "Set a reminder, an alarm or a timer; the robot says it aloud at that time. Give one of "
                    "`in_minutes`, `in_seconds` and `at`. Without this call nobody is reminded of anything."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "text": {
                            "type": "string",
                            "description": "What to say then, in the person's language ('ilacını iç'). Empty for a plain timer.",
                        },
                        "in_minutes": {
                            "type": "number",
                            "description": "Minutes from now; 90 is an hour and a half",
                        },
                        "in_seconds": {
                            "type": "number",
                            "description": "Seconds from now, when the person says seconds ('20 saniye sonra')",
                        },
                        "at": {
                            "type": "string",
                            "description": "Clock time HH:MM, 24 hours: '08:00' in the morning, '20:00' in the evening",
                        },
                        "day": {
                            "type": "string",
                            "description": "For `at`: today, tomorrow, a weekday or YYYY-MM-DD. Empty: the next time it is this late.",
                        },
                        "every_day": {"type": "boolean", "description": "Repeat it every day at `at`"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_reminders",
                "description": (
                    "Which reminders, alarms and timers are set, what you watch for (`tell_when`), and what of it has "
                    "happened lately ('ben yokken biri geldi mi')."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "cancel_reminder",
                "description": "Cancel a reminder, an alarm or a timer.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "which": {
                            "type": "string",
                            "description": "Words of it ('ilaç'), its id, or 'all'. Empty when there is only one.",
                        }
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "tell_when",
                "description": (
                    "Watch for something, and say or do something when it happens: somebody comes or leaves, a thing is "
                    "seen, the battery gets low ('biri gelirse haber ver', 'Ayşe gelince ona anahtarın masada olduğunu "
                    "söyle', 'ben gelince ışığı yak'). Do not do it now. Without this call nothing happens later."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "event": {"type": "string", "enum": ["comes", "leaves", "thing_seen", "battery_low"]},
                        "who": {
                            "type": "string",
                            "description": (
                                "Who comes or leaves: a name ('Ayşe'), 'anyone' when nobody is named, 'stranger' for somebody "
                                "you do not know. For `thing_seen` the thing ('anahtar')."
                            ),
                        },
                        "say": {
                            "type": "string",
                            "description": (
                                "The whole sentence to say then, in the person's language ('Ayşe, anahtar masanın üstünde.'). "
                                "Empty when the person only wants to know that it happened."
                            ),
                        },
                        "do": {
                            "type": "string",
                            "description": (
                                "What you do then, in the person's words ('ışığı yak', 'dans et', 'hava durumunu söyle'). "
                                "Only lights, head, dance, melody, volume, weather and time; you never drive by yourself."
                            ),
                        },
                        "every_time": {"type": "boolean", "description": "Every time it happens ('her gelen'), not only once"},
                        "until": {"type": "string", "description": "Stop at this clock time, HH:MM, when the person says so"},
                        "percent": {"type": "number", "description": "For `battery_low`, when the person names a number"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "stop_telling",
                "description": "Stop watching for something that was set with `tell_when` ('artık haber verme').",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "which": {
                            "type": "string",
                            "description": "Words of it ('Ayşe'), its id, or 'all'. Empty when there is only one.",
                        }
                    },
                },
            },
        },
    ]


__all__ = ["get_reminder_tool_definitions"]
