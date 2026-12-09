from __future__ import annotations

from typing import Any, Dict, List


def get_display_tool_definitions() -> List[Dict[str, Any]]:
    """Returns screen-agnostic display and ComfyUI image generation tool schemas."""
    return [
        {
            "type": "function",
            "function": {
                "name": "generate_display_image",
                "description": (
                    "Generate a high-quality image on the PC ComfyUI server (MiniMax H3) and display it "
                    "on the robot's display screen asynchronously. Returns immediately with a job_id "
                    "because high-quality generation takes ~50-80 seconds."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "prompt": {
                            "type": "string",
                            "description": "Detailed description of the image to create and show on the screen.",
                        },
                        "aspect_ratio": {
                            "type": "string",
                            "enum": ["16:9", "4:3", "1:1", "3:4", "2:3", "3:2", "9:16", "21:9"],
                            "default": "16:9",
                            "description": "Target aspect ratio for the generated image.",
                        },
                        "style": {
                            "type": "string",
                            "description": "Optional visual style hint (e.g. 'cinematic', 'cyberpunk', 'watercolor').",
                        },
                    },
                    "required": ["prompt"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_display_status",
                "description": (
                    "Check the status/progress of a display image generation job or inspect what image "
                    "is currently shown on the robot's display."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "job_id": {
                            "type": "string",
                            "description": "Optional generation job ID returned by generate_display_image.",
                        },
                    },
                    "required": [],
                },
            },
        },
    ]
