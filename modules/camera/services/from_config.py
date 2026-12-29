"""The camera's settings (config/config.yml with config/agent.yaml over it) as the objects that use them."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Dict

from .capture import CaptureConfig
from .imx500_reader import Imx500Config


def _section(cfg: Dict[str, Any], name: str) -> Dict[str, Any]:
    value = cfg.get(name)
    return value if isinstance(value, dict) else {}


def imx500_config(cfg: Dict[str, Any]) -> Imx500Config:
    raw = _section(cfg, "imx500")
    tracker, target = _section(raw, "tracker"), _section(raw, "target")
    usual = Imx500Config()
    return Imx500Config(
        enabled=bool(raw.get("enabled", usual.enabled)),
        model_path=str(raw.get("model_path", usual.model_path)),
        labels_path=str(raw.get("labels_path", usual.labels_path)),
        confidence=float(raw.get("confidence", usual.confidence)),
        iou=float(raw.get("iou", usual.iou)),
        max_detections=int(raw.get("max_detections", usual.max_detections)),
        publish_interval_s=float(raw.get("publish_interval_s", usual.publish_interval_s)),
        inference_rate=int(raw["inference_rate"]) if raw.get("inference_rate") is not None else None,
        preserve_aspect_ratio=bool(raw.get("preserve_aspect_ratio", usual.preserve_aspect_ratio)),
        classes_of_interest=tuple(raw.get("classes_of_interest") or ()),
        tracker_iou_threshold=float(tracker.get("iou_threshold", usual.tracker_iou_threshold)),
        tracker_max_missed=int(tracker.get("max_missed", usual.tracker_max_missed)),
        target_label=str(target.get("label", usual.target_label)),
        target_strategy=str(target.get("strategy", usual.target_strategy)),
    )


def capture_config(cfg: Dict[str, Any], imx500: Imx500Config, camera_num: int = 0) -> CaptureConfig:
    picam, usual = _section(cfg, "picamera2"), CaptureConfig()
    size = _section(cfg, "resolution")
    return CaptureConfig(
        size=(int(size.get("width", usual.size[0])), int(size.get("height", usual.size[1]))),
        pixel_format=str(picam.get("format", usual.pixel_format)),
        target_fps=int(cfg.get("fps_target", usual.target_fps)),
        backend=str(cfg.get("backend", usual.backend)),
        source=cfg.get("source", usual.source),
        jpeg_quality=int(cfg.get("jpeg_quality", usual.jpeg_quality)),
        flip=str(cfg.get("flip", usual.flip)),
        camera_num=camera_num,
        frozen_after_s=float(cfg.get("frozen_after_s", usual.frozen_after_s)),
        imx500=asdict(imx500) if imx500.enabled else None,
        bridge=dict(_section(cfg, "bridge")),
        webcam=dict(_section(cfg, "webcam")),
    )
