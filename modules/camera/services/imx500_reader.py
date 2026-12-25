"""Reads what the AI camera (IMX500) has recognised in a picture.

Needs only picamera2, so it runs in the robot itself or, on a Pi where picamera2 exists only in the system's own
Python, inside bridge_worker.py. No relative imports here for that reason.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Any, List, Optional, Sequence, Tuple

IMX500_AVAILABLE = False
IMX500_IMPORT_ERROR: Optional[str] = None

try:
    from picamera2.devices import IMX500  # type: ignore
    from picamera2.devices.imx500 import NetworkIntrinsics, postprocess_nanodet_detection  # type: ignore

    IMX500_AVAILABLE = True
except Exception as exc:
    IMX500 = None  # type: ignore
    NetworkIntrinsics = None  # type: ignore
    postprocess_nanodet_detection = None  # type: ignore
    IMX500_IMPORT_ERROR = repr(exc)

Box = Tuple[float, float, float, float]  # left, top, right, bottom as shares of the picture
Found = Tuple[int, str, float, Box]  # number and name of the kind, how sure, where


@dataclass
class Imx500Config:
    enabled: bool = True
    model_path: str = "/usr/share/imx500-models/imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp.rpk"
    labels_path: str = ""
    confidence: float = 0.50
    iou: float = 0.65
    max_detections: int = 20
    publish_interval_s: float = 0.05
    inference_rate: Optional[int] = None
    preserve_aspect_ratio: bool = True
    classes_of_interest: Sequence[str] = ()
    tracker_iou_threshold: float = 0.30
    tracker_max_missed: int = 8
    target_label: str = "person"
    target_strategy: str = "largest"


class Imx500Reader:
    def __init__(self, cfg: Imx500Config) -> None:
        self.cfg = cfg
        self._device: Optional[Any] = None
        self._intrinsics: Optional[Any] = None
        self._picam: Optional[Any] = None

    @property
    def camera_num(self) -> int:
        return int(getattr(self._device, "camera_num", 0))

    def open_device(self) -> None:
        """Load the model into the camera. Must happen before Picamera2 is opened."""
        self._device = IMX500(self.cfg.model_path)
        self._intrinsics = getattr(self._device, "network_intrinsics", None)
        if self._intrinsics is None and NetworkIntrinsics is not None:
            self._intrinsics = NetworkIntrinsics()
            self._intrinsics.task = "object detection"
        if self._intrinsics is not None:
            if str(getattr(self._intrinsics, "task", "object detection")) != "object detection":
                raise RuntimeError("IMX500 model is not an object detection model")
            labels = self._load_labels()
            if labels:
                self._intrinsics.labels = labels
            if self.cfg.inference_rate is not None:
                self._intrinsics.inference_rate = int(self.cfg.inference_rate)
            if hasattr(self._intrinsics, "preserve_aspect_ratio"):
                self._intrinsics.preserve_aspect_ratio = bool(self.cfg.preserve_aspect_ratio)
            if hasattr(self._intrinsics, "update_with_defaults"):
                self._intrinsics.update_with_defaults()
        if bool(self.cfg.preserve_aspect_ratio) and hasattr(self._device, "set_auto_aspect_ratio"):
            self._device.set_auto_aspect_ratio()

    def read(self, metadata: dict[str, Any]) -> Optional[List[Found]]:
        """What this picture's metadata says; None when the camera did not look at it."""
        if self._device is None:
            return None
        outputs = self._device.get_outputs(metadata, add_batch=True)
        if outputs is None:
            return None
        boxes, scores, classes = self._unpack(outputs)
        width, height = self._frame_size()
        wanted = {str(label).strip().lower() for label in self.cfg.classes_of_interest if str(label).strip()}
        found: List[Found] = []
        for box, score, class_id in zip(boxes, scores, classes):
            label = self._label_for(int(class_id))
            if float(score) >= float(self.cfg.confidence) and (not wanted or label.lower() in wanted):
                found.append((int(class_id), label, float(score), self._normalise_box(box, metadata, width, height)))
        return found

    def _load_labels(self) -> List[str]:
        if self.cfg.labels_path and os.path.exists(self.cfg.labels_path):
            with open(self.cfg.labels_path, "r", encoding="utf-8") as handle:
                return [line.strip() for line in handle if line.strip()]
        labels = getattr(self._intrinsics, "labels", None)
        return [str(label) for label in labels] if labels else []

    def _label_for(self, class_id: int) -> str:
        labels = getattr(self._intrinsics, "labels", None) or []
        if bool(getattr(self._intrinsics, "ignore_dash_labels", False)):
            labels = [label for label in labels if label and label != "-"]
        if 0 <= class_id < len(labels):
            return str(labels[class_id])
        return f"class_{class_id}"

    def _unpack(self, outputs: Any) -> Tuple[Any, Any, Any]:
        if outputs is None:
            return [], [], []
        try:
            n_out = len(outputs)
        except TypeError:
            return [], [], []
        if n_out == 0:
            return [], [], []

        if str(getattr(self._intrinsics, "postprocess", "")) == "nanodet" and postprocess_nanodet_detection is not None:
            dets = postprocess_nanodet_detection(
                outputs=outputs[0],
                conf=float(self.cfg.confidence),
                iou_thres=float(self.cfg.iou),
                max_out_dets=int(self.cfg.max_detections),
            )
            if dets is None or len(dets) == 0:
                return [], [], []
            boxes, scores, classes = dets[0]
            try:
                from picamera2.devices.imx500.postprocess import scale_boxes  # type: ignore

                input_w, input_h = self._device.get_input_size()
                boxes = scale_boxes(boxes, 1, 1, input_h, input_w, False, False)
            except Exception:
                pass
            return boxes, scores, classes

        if isinstance(outputs[0], dict):
            return outputs[0].get("boxes", []), outputs[0].get("scores", []), outputs[0].get("classes", [])
        if n_out < 3:
            return [], [], []
        b0, s0, c0 = outputs[0], outputs[1], outputs[2]
        if len(b0) == 0 or len(s0) == 0 or len(c0) == 0:
            return [], [], []
        return b0[0], s0[0], c0[0]

    def _normalise_box(self, box: Any, metadata: dict[str, Any], width: int, height: int) -> Tuple[float, float, float, float]:
        values = [float(value) for value in box]
        if len(values) < 4:
            return (0.0, 0.0, 0.0, 0.0)
        if bool(getattr(self._intrinsics, "bbox_normalization", False)):
            _, input_h = self._device.get_input_size()
            values = [value / float(input_h) for value in values]
        if str(getattr(self._intrinsics, "bbox_order", "yx")) == "xy":
            values = [values[1], values[0], values[3], values[2]]
        if hasattr(self._device, "convert_inference_coords") and self._picam is not None:
            x, y, box_width, box_height = self._device.convert_inference_coords(values, metadata, self._picam)
            return self._clamp_box((x / width, y / height, (x + box_width) / width, (y + box_height) / height))
        y1, x1, y2, x2 = values
        return self._clamp_box((x1, y1, x2, y2))

    def _frame_size(self) -> Tuple[int, int]:
        try:
            size = self._picam.camera_config["main"]["size"]
            return int(size[0]), int(size[1])
        except Exception:
            return 1280, 720

    @staticmethod
    def _clamp_box(box: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
        return tuple(max(0.0, min(1.0, float(value))) for value in box)  # type: ignore[return-value]
