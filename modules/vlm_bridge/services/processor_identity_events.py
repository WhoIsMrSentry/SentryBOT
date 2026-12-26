from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional
import requests

from .llm_client import generate_text
from .scene_text import is_person, scene_text
from .vision_event_bus import EVENT_HAZARD_DETECTED

logger = logging.getLogger("vlm_bridge.identity_events")
_ORIG_REQUESTS_POST = requests.post


class ProcessorIdentityEventsMixin:
    """Blind mode speech, proximity hazards, person greetings, and LLM followups."""

    def _http_post(self, url: str, **kwargs: Any):
        if requests.post is not _ORIG_REQUESTS_POST:
            return requests.post(url, **kwargs)
        sess = getattr(self, "_identity_http_session", None)
        if sess is None:
            sess = requests.Session()
            self._identity_http_session = sess
        return sess.post(url, **kwargs)

    config: Dict[str, Any]
    memory: Any
    event_bus: Optional[Any]
    last_blind_announcement: float
    last_alert_announcement: float
    _last_person_greet: Dict[str, float]
    _gateway_base: str
    mode_flags: Dict[str, bool]

    def _speaks_itself(self) -> bool:
        """Greetings and warnings come from the brain, which knows when to be quiet. Off by default."""
        return bool(self.config.get("vision", {}).get("speaks_itself", False))

    def _handle_blind_mode(self, results: List[Dict[str, Any]]) -> None:
        """Says what there is to see to somebody who cannot see it."""
        now = time.time()
        interval = float(self.config.get("vision", {}).get("blind_mode", {}).get("interval_seconds", 5.0))
        if not results or now - self.last_blind_announcement < interval:
            return
        people, things = [r for r in results if is_person(r)], [r["label"] for r in results if not is_person(r)]
        text = scene_text(people, things)
        for name in {str(r.get("name") or "Unknown") for r in people} - {"Unknown"}:
            self.memory.set_summary(name, text)
        self._send_tts(text)
        self.last_blind_announcement = now

    def _send_tts(self, text: str) -> None:
        out_text = str(text or "")
        tcfg = self.config.get("translation", {}) if isinstance(self.config.get("translation", {}), dict) else {}
        if out_text and bool(tcfg.get("enabled", False)):
            endpoint = str(tcfg.get("endpoint", "http://localhost:8080/ollama/translate"))
            source_lang = str(tcfg.get("source_lang", "auto"))
            target_lang = str(tcfg.get("target_lang", "tr"))
            timeout = float(tcfg.get("timeout", 1.5))
            try:
                resp = self._http_post(
                    endpoint,
                    params={"text": out_text, "source_lang": source_lang, "target_lang": target_lang},
                    timeout=timeout,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict) and data.get("ok") and data.get("text"):
                        out_text = str(data.get("text"))
            except Exception as exc:
                logger.debug("vlm_bridge translation failed: %s", exc)

        url = self.config.get("speak", {}).get("endpoint") or "http://127.0.0.1:8080/speak/say"
        try:
            self._http_post(url, json={"text": out_text}, timeout=1.0)
        except Exception as exc:
            logger.debug("Failed to send TTS: %s", exc)

    def _evaluate_alerts(self, results: List[Dict[str, Any]]) -> None:
        vision_cfg = self.config.get("vision", {})
        alerts_cfg = vision_cfg.get("alerts", {})
        if not alerts_cfg or not self.mode_flags.get("hazards", True):
            return

        classes = {str(c) for c in alerts_cfg.get("classes", []) if str(c).lower() not in {"person", "human", "face"}}
        if not classes:
            return
        dist_thr = float(alerts_cfg.get("distance_threshold_m", 1.0))
        announce_interval = float(alerts_cfg.get("announce_interval_s", 10.0))
        now = time.time()
        if now - self.last_alert_announcement < announce_interval:
            return

        hazards = []
        for r in results:
            lbl = str(r.get("label") or "")
            dist = r.get("distance_m")
            if lbl in classes and isinstance(dist, (int, float)) and float(dist) <= dist_thr:
                hazards.append((lbl, float(dist)))
        if not hazards:
            return

        parts = [f"{lbl} {dist:.1f}m" for lbl, dist in hazards]
        if self._speaks_itself():
            self._send_tts("Dikkat yakın tehlike: " + ", ".join(parts))
        self._emit_emotion("alert")
        if self.event_bus is not None:
            self.event_bus.publish(EVENT_HAZARD_DETECTED, {"hazards": parts})
        self.last_alert_announcement = now

    def _emit_emotion(self, emotion: str) -> None:
        try:
            from modules.gateway.url import gateway_url

            self._http_post(
                gateway_url(self._gateway_base, "/interactions/event"),
                json={"type": f"autonomy.{emotion}"},
                timeout=0.5,
            )
        except Exception:
            pass

    def _handle_person_interactions(self, results: List[Dict[str, Any]]) -> None:
        """Greets by itself, beside the brain, when ``vision.speaks_itself`` is set."""
        if not self._speaks_itself() or not self.mode_flags.get("people", True):
            return
        cooldown_s = float(self.config.get("vision", {}).get("personalization", {}).get("greet_cooldown_s", 30))
        now = time.time()
        for name in {str(r.get("name") or "Unknown") for r in results} - {"Unknown"}:
            if now - self._last_person_greet.get(name, 0.0) < cooldown_s:
                continue
            greeting = f"Merhaba {name}, seni gördüğüme sevindim."
            self._send_tts(greeting)
            self._emit_emotion("excited")
            self.memory.append_chat(name, role="system", text=f"Greeted: {greeting}")
            follow = self._ollama_followup(name)
            if follow:
                self._send_tts(follow)
                self.memory.append_chat(name, role="assistant", text=follow)
            self._last_person_greet[name] = now

    def _ollama_followup(self, name: str) -> Optional[str]:
        rec = self.memory.get_person(name) or {}
        last_sum = (rec.get("last_summary") or {}).get("text")
        prompt = (
            f"{name} ile karsilastin. {('Ozet: ' + last_sum) if last_sum else ''} "
            "Turkce sicak ve dogal bir karsilama yap. 2 cumle kur; "
            "ilk cumle samimi selamlama, ikinci cumle baglama uygun kisa bir takip sorusu olsun."
        )
        from modules.common.model_roles import (
            DEFAULT_CHAT_MODEL,
            explicit_single_model_mode,
            resolve_role_model,
        )

        ollama_section = self.config.get("ollama", {}) if isinstance(self.config.get("ollama", {}), dict) else {}
        llm_cfg = dict(ollama_section)
        # Companion greeting followups use the companion chat model, NOT the vision model.
        followup_cfg = self.config.get("followup_llm", {}) if isinstance(self.config.get("followup_llm", {}), dict) else {}
        if followup_cfg:
            llm_cfg.update(followup_cfg)
        if explicit_single_model_mode(self.config) is True:
            llm_cfg["model"] = str(llm_cfg.get("model") or DEFAULT_CHAT_MODEL).strip() or DEFAULT_CHAT_MODEL
        else:
            roles_map = (
                (self.config.get("models") or {}).get("roles", {})
                if isinstance(self.config.get("models"), dict)
                else {}
            )
            llm_cfg["model"] = (
                str(
                    llm_cfg.get("followup_model")
                    or (roles_map.get("followup") if isinstance(roles_map, dict) else "")
                    or (roles_map.get("chat") if isinstance(roles_map, dict) else "")
                    or resolve_role_model({"agent": self.config.get("agent", {}), "models": self.config.get("models", {})}, "followup", fallback=DEFAULT_CHAT_MODEL)
                ).strip()
                or DEFAULT_CHAT_MODEL
            )
        timeout = float(llm_cfg.get("timeout", 4.0))
        return generate_text(prompt, llm_cfg, timeout=timeout, response_lang="tr")
