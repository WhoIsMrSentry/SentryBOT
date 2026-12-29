from __future__ import annotations

import copy
import json
import random
from pathlib import Path
from typing import Any, Dict, Optional

from .config import RuntimeConfig

ASPECT_RATIO_ALIASES: Dict[str, str] = {
    "1:1": "1:1 (Square)",
    "1:1 (square)": "1:1 (Square)",
    "square": "1:1 (Square)",
    "2:3": "2:3 (Portrait Photo)",
    "2:3 (portrait photo)": "2:3 (Portrait Photo)",
    "portrait": "2:3 (Portrait Photo)",
    "3:2": "3:2 (Photo)",
    "3:2 (photo)": "3:2 (Photo)",
    "photo": "3:2 (Photo)",
    "3:4": "3:4 (Portrait Standard)",
    "3:4 (portrait standard)": "3:4 (Portrait Standard)",
    "4:3": "4:3 (Standard)",
    "4:3 (standard)": "4:3 (Standard)",
    "9:16": "9:16 (Portrait Widescreen)",
    "9:16 (portrait widescreen)": "9:16 (Portrait Widescreen)",
    "vertical": "9:16 (Portrait Widescreen)",
    "16:9": "16:9 (Widescreen)",
    "16:9 (widescreen)": "16:9 (Widescreen)",
    "widescreen": "16:9 (Widescreen)",
    "landscape": "16:9 (Widescreen)",
    "21:9": "21:9 (Ultrawide)",
    "21:9 (ultrawide)": "21:9 (Ultrawide)",
    "ultrawide": "21:9 (Ultrawide)",
}


def normalize_aspect_ratio(raw: Optional[str], fallback: str = "16:9 (Widescreen)") -> str:
    """Map short ratios ('16:9', '3:4') or labels to ComfyUI ResolutionSelector options."""
    key = str(raw or "").strip().lower()
    if key in ASPECT_RATIO_ALIASES:
        return ASPECT_RATIO_ALIASES[key]
    fb_key = str(fallback or "16:9 (Widescreen)").strip().lower()
    return ASPECT_RATIO_ALIASES.get(fb_key, "16:9 (Widescreen)")


def infer_aspect_ratio(
    requested: Optional[str],
    target_width: Optional[int],
    target_height: Optional[int],
    fallback: str = "16:9 (Widescreen)",
) -> str:
    """Choose explicit aspect ratio or infer nearest Ratio when screen dimensions are given."""
    if requested and str(requested).strip():
        return normalize_aspect_ratio(requested, fallback=fallback)
    if target_width and target_height and target_width > 0 and target_height > 0:
        ratio = float(target_width) / float(target_height)
        candidates = (
            (1.0, "1:1 (Square)"),
            (2.0 / 3.0, "2:3 (Portrait Photo)"),
            (3.0 / 2.0, "3:2 (Photo)"),
            (3.0 / 4.0, "3:4 (Portrait Standard)"),
            (4.0 / 3.0, "4:3 (Standard)"),
            (9.0 / 16.0, "9:16 (Portrait Widescreen)"),
            (16.0 / 9.0, "16:9 (Widescreen)"),
            (21.0 / 9.0, "21:9 (Ultrawide)"),
        )
        return min(candidates, key=lambda item: abs(item[0] - ratio))[1]
    return normalize_aspect_ratio(fallback)


def build_minimax_h3_api_workflow(
    cfg: RuntimeConfig,
    *,
    prompt_text: str,
    aspect_ratio: str,
    megapixels: float,
    seed: Optional[int] = None,
    steps: Optional[int] = None,
    filename_prefix: Optional[str] = None,
) -> tuple[Dict[str, Any], int]:
    """Build a ComfyUI API-format workflow graph for MiniMax H3 Image (8 GB VRAM profile)."""
    chosen_seed = int(seed) if seed is not None else random.SystemRandom().randint(1, 2**48 - 1)
    chosen_steps = max(1, int(steps if steps is not None else cfg.default_steps))
    chosen_mp = max(0.25, min(16.0, float(megapixels)))
    prefix = str(filename_prefix or cfg.default_filename_prefix or "sentrybot/h3").strip()

    if cfg.comfy_workflow_path:
        custom = _load_and_patch_custom_workflow(
            Path(cfg.comfy_workflow_path),
            prompt_text=prompt_text,
            aspect_ratio=aspect_ratio,
            megapixels=chosen_mp,
            seed=chosen_seed,
            steps=chosen_steps,
            prefix=prefix,
        )
        if custom is not None:
            return custom, chosen_seed

    graph: Dict[str, Any] = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {
                "unet_name": cfg.comfy_unet_name,
                "weight_dtype": "default",
            },
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": cfg.comfy_clip_name,
                "type": "minimax",
                "device": "default",
            },
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {
                "vae_name": cfg.comfy_vae_name,
            },
        },
        "24": {
            "class_type": "ResolutionSelector",
            "inputs": {
                "aspect_ratio": aspect_ratio,
                "megapixels": chosen_mp,
                "multiple": 32,
            },
        },
        "30": {
            "class_type": "MiniMaxH3ImageConditioning",
            "inputs": {
                "clip": ["2", 0],
                "vae": ["3", 0],
                "prompt": prompt_text,
                "width": ["24", 0],
                "height": ["24", 1],
            },
        },
        "31": {
            "class_type": "ConditioningZeroOut",
            "inputs": {
                "conditioning": ["30", 0],
            },
        },
        "35": {
            "class_type": "RandomNoise",
            "inputs": {
                "noise_seed": chosen_seed,
            },
        },
        "36": {
            "class_type": "CFGGuider",
            "inputs": {
                "model": ["1", 0],
                "positive": ["30", 0],
                "negative": ["31", 0],
                "cfg": float(cfg.default_cfg),
            },
        },
        "37": {
            "class_type": "BasicScheduler",
            "inputs": {
                "model": ["1", 0],
                "scheduler": "simple",
                "steps": chosen_steps,
                "denoise": 1.0,
            },
        },
        "38": {
            "class_type": "SamplerLCM",
            "inputs": {
                "s_noise": 1.1,
                "s_noise_end": 0.9,
                "noise_clip_std": 0.0,
            },
        },
        "39": {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {
                "noise": ["35", 0],
                "guider": ["36", 0],
                "sampler": ["38", 0],
                "sigmas": ["37", 0],
                "latent_image": ["30", 1],
            },
        },
        "33": {
            "class_type": "VAEDecodeTiled",
            "inputs": {
                "samples": ["39", 0],
                "vae": ["3", 0],
                "tile_size": int(cfg.default_tile_size),
                "overlap": 64,
                "temporal_size": 64,
                "temporal_overlap": 8,
            },
        },
        "34": {
            "class_type": "SaveImage",
            "inputs": {
                "images": ["33", 0],
                "filename_prefix": prefix,
            },
        },
    }
    return graph, chosen_seed


def _load_and_patch_custom_workflow(
    path: Path,
    *,
    prompt_text: str,
    aspect_ratio: str,
    megapixels: float,
    seed: int,
    steps: int,
    prefix: str,
) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "nodes" in raw:
        return None
    graph = copy.deepcopy(raw)
    for node in graph.values():
        if not isinstance(node, dict):
            continue
        ctype = str(node.get("class_type", ""))
        inputs = node.setdefault("inputs", {})
        if not isinstance(inputs, dict):
            continue
        if ctype == "MiniMaxH3ImageConditioning" and isinstance(inputs.get("prompt"), str):
            inputs["prompt"] = prompt_text
        elif ctype == "CLIPTextEncode" and isinstance(inputs.get("text"), str):
            inputs["text"] = prompt_text
        elif ctype == "ResolutionSelector":
            inputs["aspect_ratio"] = aspect_ratio
            inputs["megapixels"] = megapixels
        elif ctype == "RandomNoise":
            inputs["noise_seed"] = seed
        elif ctype == "KSampler":
            inputs["seed"] = seed
            inputs["steps"] = steps
        elif ctype == "BasicScheduler":
            inputs["steps"] = steps
        elif ctype == "SaveImage":
            inputs["filename_prefix"] = prefix
    return graph
