from __future__ import annotations

from typing import Any, Dict, List


def get_perception_tool_definitions() -> List[Dict[str, Any]]:
    """Returns memory, map, vision, and social reasoning tool schemas for Agent Core."""
    return [
        {
            "type": "function",
            "function": {
                "name": "search_memory",
                "description": "Search your episodic, world RAG, and semantic chat databases for past events, facts, object locations, dialogues, or preferences.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search query or question"}
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "remember_fact",
                "description": "Store a durable fact, user preference, or object location in long-term memory. It only keeps it; to be reminded of something at a time, call `set_reminder`.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "fact": {
                            "type": "string",
                            "description": "Complete self-contained sentence describing the fact to remember",
                        },
                        "category": {
                            "type": "string",
                            "description": "Category: observation|people|places|objects|habits|events",
                        },
                        "subject": {
                            "type": "string",
                            "description": "Short key or subject name (e.g. 'yedek_anahtar', 'Emir', 'kahve')",
                        },
                    },
                    "required": ["fact"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_social_memory",
                "description": "Search a person's social memory: preferences, moments, and trust relationship.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Person's name"},
                        "query": {
                            "type": "string",
                            "description": "Optional relevance filter",
                        },
                    },
                    "required": ["name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_vision",
                "description": "Who and what the camera shows right now, in one text. Instant.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_location",
                "description": "Get your current topological map location.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "pathfind",
                "description": "Finds a path from your current location to a known room/node.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "destination": {
                            "type": "string",
                            "description": "Target map node name",
                        }
                    },
                    "required": ["destination"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "update_location",
                "description": "Update current location and learn it if it is a new place.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "location": {
                            "type": "string",
                            "description": "Current location name",
                        },
                    },
                    "required": ["location"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "connect_locations",
                "description": "Connect two map locations and learn unknown nodes.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "source": {
                            "type": "string",
                            "description": "Source location",
                        },
                        "destination": {
                            "type": "string",
                            "description": "Destination location",
                        },
                    },
                    "required": ["source", "destination"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_locations",
                "description": "List all known map locations.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_visual_context",
                "description": "Who and what the camera shows right now, in one text. Instant.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "describe_scene",
                "description": "Look again through the camera now and describe the whole scene.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "remember_person",
                "description": "Save who somebody is ('bu Ayşe', 'ben Ayşe', 'beni hatırla', 'Ali benim kardeşim'). If they stand in front of the camera their face is learned too. Ask for the name when nobody has said it. Give the relationship only when somebody said it.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Person's name"},
                        "relationship": {
                            "type": "string",
                            "enum": ["family", "friend", "known", "stranger"],
                            "description": "What this person is to the speaker; a sister or a father is 'family'",
                        },
                    },
                    "required": ["name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "update_person_relationship",
                "description": "Update the relationship or recognition level of a known person by their ID.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "person_id": {
                            "type": "string",
                            "description": "Person's unique ID",
                        },
                        "relationship": {
                            "type": "string",
                            "description": "New relationship type",
                        },
                        "recognition_level": {
                            "type": "integer",
                            "description": "New recognition level 0-5",
                        },
                    },
                    "required": ["person_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "find_object",
                "description": "Find a thing somebody misses or asks about ('anahtarım nerede', 'gözlüğümü gördün mü', 'where is my phone'). Looks around with the camera and tells where and when the thing was seen last. Always use it before you say where a thing is. Not for rooms or people.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "Only the thing, as a plain Turkish noun without an ending: 'anahtar', 'gözlük', 'araba anahtarı'",
                        }
                    },
                    "required": ["name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "ask_vlm_about_scene",
                "description": "Ask the vision-language model a specific question about the current camera view (or visible screen/objects/people in front of the camera). Use for detailed scene or person identification before web search.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "question": {
                            "type": "string",
                            "description": "What somebody wants to know about the scene; leave it out to use their own words",
                        }
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "focus_person",
                "description": "Request the robot to look at (focus on) a specific person by name.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "Person's name (e.g., 'Emir', 'Alice')",
                        }
                    },
                    "required": ["name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "start_owner_follow",
                "description": "Keep looking at the owner: the head turns after them ('beni takip et'). The wheels stay still.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "stop_follow",
                "description": "Stop any active follow mode (regular or owner).",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_text_ocr",
                "description": "Read printed, handwritten, or on-screen text (names, titles, signs, labels) visible in the camera view using OCR or VLM fallback.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "register_face",
                "description": "Learn the face in front of the camera under this name ('yüzümü kaydet', 'learn my face').",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "Person's name to associate with the visible face.",
                        }
                    },
                    "required": ["name"],
                },
            },
        },
    ]
