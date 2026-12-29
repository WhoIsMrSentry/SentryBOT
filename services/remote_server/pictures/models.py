from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    aspect_ratio: Optional[str] = Field(default=None, max_length=64)
    megapixels: Optional[float] = Field(default=None, ge=0.25, le=16.0)
    seed: Optional[int] = Field(default=None, ge=0)
    steps: Optional[int] = Field(default=None, ge=1, le=50)
    enhance_prompt: Optional[bool] = Field(default=None)
    style: Optional[str] = Field(default="", max_length=256)
    target_width: Optional[int] = Field(default=None, ge=32, le=7680)
    target_height: Optional[int] = Field(default=None, ge=32, le=4320)
    wait: bool = Field(default=False)


class JobStatusResponse(BaseModel):
    ok: bool = True
    job_id: str
    status: str
    progress: float = 0.0
    stage: str = ""
    prompt_raw: str = ""
    prompt_used: str = ""
    aspect_ratio: str = ""
    megapixels: float = 4.0
    seed: int = 0
    width: int = 0
    height: int = 0
    comfy_prompt_id: str = ""
    duration_s: float = 0.0
    error: str = ""
    has_image: bool = False
    image_bytes: int = 0
    mime_type: str = "image/png"
    meta: Dict[str, Any] = Field(default_factory=dict)
