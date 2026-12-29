from __future__ import annotations

import logging
from typing import Any, Dict

from ..introductions import is_a_name, is_in_front, was_said
from ..tool_picker import fold

logger = logging.getLogger("agent.tools.vision")

_ALL_THERE_IS = (
    "(You see this now; it is newer than anything said before. 'Soran kişi' is the person you answer: 'sen'.)"
)
_LEARN_FACE_S = 8.0  # several pictures of the next two seconds, and finding the face in each


class VisionToolsMixin:
    """Vision and Perception tools for ToolRegistry."""

    heard: str = ""  # the sentence that is being answered, and the one before it
    heard_before: str = ""

    def _scene(self) -> str:
        """The one text about what the camera shows; the prompt of every question carries it too."""
        if not self.client:
            return "Error: Vision client disconnected."
        try:
            resp = self._http.get("vlm/context/latest", timeout=2.0)
            if resp.status_code != 200:
                return f"Error: the camera module answered HTTP {resp.status_code}."
            return str(resp.json().get("text") or "Error: the camera module told nothing.")
        except Exception as exc:
            return f"Failed to look through the camera: {exc}"

    def get_vision(self) -> str:
        return self._scene()

    def get_visual_context(self) -> str:
        return self._scene()

    def describe_scene(self) -> str:
        """Look again now, with the camera model."""
        try:
            resp = self._http.post("vlm/context/refresh", json_data={}, timeout=self._look_timeout())
            text = (resp.json().get("context") or {}).get("text") if resp.status_code == 200 else ""
        except Exception as exc:
            logger.info("a new look at the scene failed: %s", exc)
            text = ""
        return str(text or "") or self._scene()

    def _camera_did(self, path: str, body: Dict[str, Any], *, timeout: float = 2.0) -> Dict[str, Any]:
        """What the camera module says it did; raises with its reason when it did not do it."""
        resp = self._http.post(path, json_data=body, timeout=timeout)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        said = resp.json()
        if isinstance(said, dict) and said.get("ok") is False:
            head = said.get("head") if isinstance(said.get("head"), dict) else {}
            raise RuntimeError(str(said.get("error") or said.get("reason") or head.get("reason") or "refused"))
        return said if isinstance(said, dict) else {}

    def _look_timeout(self) -> float:
        return max(2.0, float(self.vlm_ask_timeout_s))

    def remember_person(self, name: str, relationship: str = "") -> str:
        """Save a person, or add what is new about one; with their face when they are the one in front."""
        return self._save_person(name, relationship, is_in_front(name, self.heard, self.heard_before))

    def register_face(self, name: str) -> str:
        """Save the person in front of the camera with their face."""
        return self._save_person(name, "", True)

    def _save_person(self, name: str, relationship: str, face: bool) -> str:
        name = str(name or "").strip()
        if not is_a_name(name) or (face and not self._is_their_name(name)):
            return "Nobody was saved: failed, they have not said their name. Ask for it now."
        given = {"name": name, "relationship": relationship, "face": face}
        try:
            person = self._camera_did("vlm/person/remember", given, timeout=_LEARN_FACE_S if face else 2.0)
        except Exception as exc:
            return f"Failed to remember person: {exc}"
        learned = person.get("face") or {}
        if learned and not learned.get("ok"):
            return f"Only the name {name} was saved, NOT the face. Tell them why: {learned.get('message')}"
        said = f"Remembered the name {name} ({person.get('relationship')})."
        return f"{said} Their face too: I recognise {name} from now on." if learned else said

    def _is_their_name(self, name: str) -> bool:
        """A face is only saved under a name that was said, or that the robot already knows; never under a guess."""
        state = getattr(self, "world_state", None)
        speaker = str(state.get_state().get("speaker") or "") if state is not None else ""
        return was_said(name, self.heard, self.heard_before) or fold(name) == fold(speaker)

    def update_person_relationship(
        self, person_id: str, relationship: str = "", recognition_level: int = -1
    ) -> str:
        """Update a person's relationship or level."""
        wanted = {"person_id": person_id, "relationship": relationship, "recognition_level": recognition_level}
        try:
            self._camera_did("vlm/person/relationship", wanted)
            return f"Updated person {person_id}."
        except Exception as exc:
            return f"Failed to update person: {exc}"

    def ask_vlm_about_scene(self, question: str = "") -> str:
        """Look now and say what is there; the answer is made from that list. Without a question it is what was just said."""
        try:
            resp = self._http.post(
                "vlm/ask",
                json_data={"question": question or self.heard},
                timeout=self._look_timeout(),
            )
            if resp.status_code != 200:
                return f"VLM question failed: HTTP {resp.status_code}"
            seen = resp.json()
            return f"{seen['text']} {_ALL_THERE_IS}" if seen.get("ok") else f"You could not look: failed, {seen.get('text')}"
        except Exception as exc:
            logger.info("the camera model did not answer: %s", exc)
            return f"Görüntü işleme gecikti; soruya bakılamadı. Bilinen: {self._scene()}"

    def focus_person(self, name: str) -> str:
        """Request the robot to focus on (look at) a specific person."""
        try:
            self._camera_did("vlm/focus/person", {"name": name})
            return f"Focusing on {name}."
        except Exception as exc:
            return f"Focus on {name} failed: {exc}"

    def start_owner_follow(self) -> str:
        """Start special owner-follow mode (higher priority than regular follow)."""
        try:
            said = self._camera_did("vlm/follow/owner/start", {})
            if said.get("note") == "owner_face_unknown":
                return "Following whoever is nearest, because nobody has shown me the owner's face yet."
            if said.get("in_view") is False:
                return f"I do not see {said.get('target')} right now; I follow them as soon as they are in view."
            return f"Following {said.get('target') or 'the owner'}."
        except Exception as exc:
            return f"Owner follow failed: {exc}"

    def stop_follow(self) -> str:
        """Stop any active follow mode."""
        try:
            self._camera_did("vlm/follow/stop", {})
            return "Follow mode stopped."
        except Exception as exc:
            return f"Stop follow failed: {exc}"

    def read_text_ocr(self) -> str:
        """Run OCR on the current camera frame through gateway vlm/ocr."""
        try:
            data = self._camera_did("vlm/ocr", {}, timeout=8.0)
            text = str(data.get("text") or data.get("full_text") or "").strip()
            if text:
                return f"OCR text: {text}"
            lines = data.get("lines") or data.get("results") or []
            return f"OCR lines: {lines}" if lines else "No text detected in the camera frame."
        except Exception as exc:
            return f"OCR failed: {exc}"
