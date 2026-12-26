from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict, List, Optional

from modules.cognitive_memory.services.people_memory import PeopleMemory

from .action_dispatcher import VisionActionDispatcher
from .face_manager import FaceManager
from .google_vlm_client import create_vision_llm_client
from .head_control_arbiter import HeadControlArbiter
from .model_gate import ModelGate
from .object_finder import ObjectFinder
from .people_watch import PeopleWatch
from .person_identity import PersonIdentityManager
from .scene_text import SceneWatch
from .semantic_describer import SemanticDescriber
from .soft_gaze import SoftGaze
from .surroundings import Surroundings
from .vision_event_bus import VisionEventBus
from .visual_context import VisualContextCache

logger = logging.getLogger("vlm_bridge.processor")


def _section(cfg: Any, name: str) -> Dict[str, Any]:
    found = cfg.get(name) if isinstance(cfg, dict) else None
    return found if isinstance(found, dict) else {}


class ProcessorInitMixin:
    """Initialization mixin for VisionProcessor."""

    def _init_vision_processor(self, config: Dict[str, Any]) -> None:
        try:
            from modules.gateway.url import resolve_gateway_base_url, rewrite_loopback_urls

            self._gateway_base = resolve_gateway_base_url(config)
            config = rewrite_loopback_urls(config, self._gateway_base)
        except Exception:
            self._gateway_base = "http://127.0.0.1:8080"
        self.config = config
        vision_cfg = config.get("vision", {}) if isinstance(config, dict) else {}
        try:
            from .runtime_vision import apply_runtime_vision_profile

            vision_cfg = apply_runtime_vision_profile(vision_cfg if isinstance(vision_cfg, dict) else {})
        except Exception:
            vision_cfg = vision_cfg if isinstance(vision_cfg, dict) else {}

        self.processing_mode = str(vision_cfg.get("processing_mode", "local")).strip().lower()
        self.hybrid_local_capture = bool(vision_cfg.get("hybrid_local_capture", False))
        self._camera_hardware_available = False
        self.camera_source = vision_cfg.get("camera_source", 0)
        self._max_camera_wait_attempts = max(1, int(vision_cfg.get("max_camera_wait_attempts", 5)))
        self._camera_gave_up = False
        self._camera_off_after_s = float(vision_cfg.get("camera_off_after_s", 3.0))
        self._context_max_age_s = max(5.0, float(vision_cfg.get("context_max_age_s", 45.0)))
        self._described_lasts_s = float(vision_cfg.get("described_lasts_s", 600.0))
        self.conf_threshold = float(vision_cfg.get("confidence_threshold", 0.5))

        self.mode_flags = self._init_mode_flags(vision_cfg)
        self.mode_categories = self._init_mode_categories(vision_cfg, self.mode_flags)
        self._apply_aliases_and_disabled(vision_cfg)
        self.mode_profiles = self._init_mode_profiles(vision_cfg, self.mode_flags)

        self.face_manager: Optional[FaceManager] = None
        try:
            self.face_manager = FaceManager(cfg=_section(vision_cfg, "recognition"))
        except Exception as exc:
            logger.warning("faces will not be recognised: %s", exc)

        self._stop_event = threading.Event()
        self._capture_thread: Optional[threading.Thread] = None
        self._inference_thread: Optional[threading.Thread] = None

        self._frame_lock = threading.Lock()
        self._follow_lock = threading.RLock()
        self._latest_raw_frame: Optional[Any] = None
        self._last_frame_size = (640, 480)
        self._frame_number, self._frame_at = 0, float("-inf")
        self._latest_annotated_frame: Optional[bytes] = None

        self.latest_results: List[Dict[str, Any]] = []
        self.blind_mode_enabled = bool(vision_cfg.get("blind_mode", {}).get("enabled", False))
        self.last_blind_announcement = 0.0
        self.last_alert_announcement = 0.0
        self._last_person_greet: Dict[str, float] = {}
        self._last_face_emotion_event: Dict[str, tuple[str, float]] = {}
        emotion_cfg = _section(vision_cfg, "face_emotion")
        self._face_emotion_event_cooldown_s = float(emotion_cfg.get("event_cooldown_s", 8.0))
        self._face_emotion_event_min_confidence = float(emotion_cfg.get("event_min_confidence", 0.8))

        follow_cfg = vision_cfg.get("follow", {}) if isinstance(vision_cfg.get("follow"), dict) else {}
        self._follow_cfg = {
            **follow_cfg,
            "enabled": bool(follow_cfg.get("enabled", True)),
            "track_interval_s": float(follow_cfg.get("track_interval_s", 0.12)),
            "hfov_deg": float(follow_cfg.get("hfov_deg", 66.0)),
            "vfov_deg": float(follow_cfg.get("vfov_deg", 52.0)),
            "gain": float(follow_cfg.get("gain", 0.6)),
            "camera_on_head": bool(follow_cfg.get("camera_on_head", True)),
            "frame_latency_s": float(follow_cfg.get("frame_latency_s", 0.15)),
            "invert_pan": bool(follow_cfg.get("invert_pan", False)),
            "invert_tilt": bool(follow_cfg.get("invert_tilt", False)),
            "send_fail_pause_s": float(follow_cfg.get("send_fail_pause_s", 2.0)),
            "center_pan": int(follow_cfg.get("center_pan", 90)),
            "center_tilt": int(follow_cfg.get("center_tilt", 90)),
            "min_pan": int(follow_cfg.get("min_pan", 35)),
            "max_pan": int(follow_cfg.get("max_pan", 145)),
            "min_tilt": int(follow_cfg.get("min_tilt", 65)),
            "max_tilt": int(follow_cfg.get("max_tilt", 125)),
            "max_lost_frames": int(follow_cfg.get("max_lost_frames", 18)),
            "sweep_enabled": bool(follow_cfg.get("sweep_enabled", True)),
            "sweep_after_lost_frames": int(follow_cfg.get("sweep_after_lost_frames", 4)),
            "sweep_max_steps": int(follow_cfg.get("sweep_max_steps", 12)),
            "sweep_step_deg": float(follow_cfg.get("sweep_step_deg", 4.0)),
            "sweep_span_deg": float(follow_cfg.get("sweep_span_deg", 24.0)),
        }
        self._follow_active = False
        self._follow_target = None
        self._follow_tracker = None
        self._follow_lost_frames = 0
        self._follow_last_track_ts = 0.0
        self._follow_current_bbox = None
        self._track_callback = None

        self.semantic = SemanticDescriber(config)
        self.memory = PeopleMemory()

        self.person_identity = PersonIdentityManager(
            store_path=vision_cfg.get("person_identity_store", ""),
            face_manager=self.face_manager,
            people_memory=self.memory,
        )
        self.visual_context_cache = VisualContextCache(
            max_history=max(1, int(_section(config, "visual_context").get("cache_history_size", 5)))
        )

        vlm_cfg = _section(config, "vision_llm")
        self.model_gate = ModelGate(_section(vlm_cfg, "gate"))
        self.vlm_client: Optional[Any] = None
        if vlm_cfg.get("enabled", True):
            try:
                self.vlm_client = create_vision_llm_client(config, self.model_gate)
                logger.info("camera model: %s", self.vlm_client.model)
            except Exception as exc:
                logger.warning("no camera model: %s", exc)

        actions_cfg = config.get("actions", {}) if isinstance(config, dict) else {}
        endpoint = str(actions_cfg.get("endpoint", "http://localhost:8080/autonomy/apply_actions"))
        timeout = float(actions_cfg.get("timeout", 1.5))
        enabled = bool(actions_cfg.get("default_apply", False))
        self.action_dispatcher = VisionActionDispatcher(endpoint=endpoint, timeout=timeout, enabled=enabled)
        self.event_bus = VisionEventBus()
        self.head_arbiter = HeadControlArbiter(self._follow_cfg)
        self.head_arbiter.set_move_callback(self._send_track)
        self.people_watch = PeopleWatch(
            _section(vision_cfg, "people"),
            faces=self.face_manager,
            identity=self.person_identity,
            publish=self.event_bus.publish,
            hfov_deg=self._follow_cfg["hfov_deg"],
        )
        self.scene_watch = SceneWatch(
            float(vision_cfg.get("scene_settles_s", 2.0)), float(vision_cfg.get("room_looked_at_again_s", 180.0))
        )
        self.surroundings = Surroundings(vision_cfg.get("surroundings"), self)
        self.soft_gaze = SoftGaze(vision_cfg.get("gaze"), self)
        self.object_finder = ObjectFinder(vision_cfg.get("finding"), self)

        if self.processing_mode == "local":
            logger.info("[vlm_bridge] Local mode: YuNet + SFace faces, CSRT tracking")
        else:
            logger.info("[vlm_bridge] Remote mode: waiting for /vlm/results payloads")

        self._onsensor_bus: Optional[Any] = None
        self._onsensor_unsub: Optional[Callable[[], None]] = None
        self._onsensor_lock = threading.Lock()
        self._latest_onsensor: Optional[Any] = None

        self._realtime_profiles: Dict[str, Dict[str, Any]] = {
            "fast": {
                "vlm_timeout_s": 14.0,
                "follow_track_interval_s": 0.10,
            },
            "normal": {
                "vlm_timeout_s": 20.0,
                "follow_track_interval_s": 0.12,
            },
        }
        self._active_realtime_profile = "fast"
