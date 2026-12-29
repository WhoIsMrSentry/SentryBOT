"""What the painter is told; the usual values stand in ../config.yml under `pictures`."""
from __future__ import annotations

from pydantic import BaseModel


class RuntimeConfig(BaseModel):
    ollama_base_url: str
    comfy_url: str
    comfy_timeout_s: float
    comfy_poll_interval_s: float
    comfy_job_timeout_s: float
    comfy_workflow_path: str
    comfy_unet_name: str
    comfy_clip_name: str
    comfy_vae_name: str
    default_aspect_ratio: str
    default_megapixels: float
    default_steps: int
    default_cfg: float
    default_tile_size: int
    default_filename_prefix: str
    enhance_prompt: bool
    enhance_model: str
    enhance_timeout_s: float
    unload_ollama_before_gen: bool
    free_comfy_after_gen: bool
    max_jobs_history: int
    output_cache_dir: str
