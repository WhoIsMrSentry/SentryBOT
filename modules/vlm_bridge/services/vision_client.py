"""What every camera model has in common: who may ask, how a picture is sent and how the answer is read."""
from __future__ import annotations

import base64
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional

from . import vision_prompts
from .model_gate import NEW_PERSON, QUESTION, SCENE, Dropped, ModelGate, Turn
from .picture_fit import fit_picture

logger = logging.getLogger("vlm_bridge.vision_client")

DEFAULTS: Dict[str, Any] = {
    "max_image_width": 640,
    "jpeg_quality": 70,
    "sharp": {"max_image_width": 1280, "jpeg_quality": 85},  # for a person who asks: small things are lost in 640
    # The longest answer to each kind of question; a JSON answer that is cut off cannot be read.
    "answer_tokens": {"scene": 700, "things": 900, "person": 120, "text": 700},
}


def encode_picture(frame: Any, max_width: int = 640, jpeg_quality: int = 70) -> str:
    """The picture in the shape the model sees best, as base64 JPEG."""
    import cv2

    ok, jpeg = cv2.imencode(".jpg", fit_picture(frame, max_width), [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])
    if not ok:
        raise ValueError("the picture cannot be written as JPEG")
    return base64.b64encode(jpeg.tobytes()).decode("ascii")


def parse_answer(text: str) -> Dict[str, Any]:
    """The JSON object in the answer, whatever is written around it, and the answer itself as ``raw_text``."""
    text = str(text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    braces = re.search(r"\{.*\}", text, re.DOTALL)
    for part in (text, fenced and fenced.group(1), braces and braces.group(0)):
        try:
            found = json.loads(part or "")
        except ValueError:
            continue
        if isinstance(found, dict):
            return {"raw_text": text, **found}
    cut_off = re.findall(r'"(\w+)"\s*:\s*"([^"]*)"', text)
    return {**dict(reversed(cut_off)), "raw_text": text}


def _words(value: Any) -> str:
    """A field the model was to leave empty often says so instead."""
    text = " ".join(str(value or "").split()).strip(" .")
    return "" if text.lower() in {"boş", "bos", "yok", "none", "null", "-"} else text


_GENDER = re.compile(r"\b(?:erkek|erkeğ|kadın|adam|kız)(?P<of>[ıi]n)?\b", re.IGNORECASE)


def without_gender(text: str) -> str:
    """The model is told not to guess it and does so now and then."""
    return _GENDER.sub(lambda found: "kişinin" if found["of"] else "kişi", text)


def _things(listed: List[Any]) -> List[Dict[str, str]]:
    things: Dict[Any, Dict[str, str]] = {}
    for item in listed:
        thing = {key: _words(item.get(key)) for key in ("name", "side", "where")} if isinstance(item, dict) else {}
        if thing.get("name"):
            things.setdefault(tuple(thing.values()), thing)  # the model may write the same line again and again
    return list(things.values())


class VisionClient:
    """Asks one model about one picture; ``None`` when it was not the time to ask or nobody answered."""

    model: str = ""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None, gate: Optional[ModelGate] = None) -> None:
        cfg = cfg or {}
        self.gate = gate or ModelGate(cfg.get("gate"))
        self.max_image_width = int(cfg.get("max_image_width", DEFAULTS["max_image_width"]))
        self.jpeg_quality = int(cfg.get("jpeg_quality", DEFAULTS["jpeg_quality"]))
        self.sharp = {**DEFAULTS["sharp"], **(cfg.get("sharp") or {})}
        self.answer_tokens = {**DEFAULTS["answer_tokens"], **(cfg.get("answer_tokens") or {})}
        self._answers, self._errors = 0, 0

    def _call_model(self, prompt: str, image_b64: str, tokens: int, turn: Turn) -> str:
        """The answer in words."""
        raise NotImplementedError

    def analyze_frame(
        self, frame: Any, *, reason: str = SCENE, custom_prompt: str = "", num_predict: Optional[int] = None, sharp: bool = False
    ) -> Optional[Dict[str, Any]]:
        """Ask about a picture; without ``custom_prompt`` what is to be seen in it."""
        width, quality = self.max_image_width, self.jpeg_quality
        if sharp:
            width, quality = int(self.sharp["max_image_width"]), int(self.sharp["jpeg_quality"])
        with self.gate.turn(reason) as turn:
            if turn is None:
                return None
            started = time.monotonic()
            try:
                picture = encode_picture(frame, max_width=width, jpeg_quality=quality)
                tokens = int(num_predict or self.answer_tokens["scene"])
                text = self._call_model(custom_prompt or vision_prompts.SCENE, picture, tokens, turn)
            except Dropped:
                logger.info("a look (%s) was dropped: somebody needs the model", reason)
                return None
            except Exception as exc:
                self._errors += 1
                logger.warning("the camera model did not answer (%s): %s", reason, exc)
                return None
            if not text:
                return None
            turn.answered = True
            self._answers += 1
            logger.info("the camera model answered (%s) after %.0f ms", reason, 1000 * (time.monotonic() - started))
            return parse_answer(text)

    def list_things(self, frame: Any, question: str) -> Optional[Dict[str, Any]]:
        """Somebody asked something about the picture: all there is in it, for the answer to be made from."""
        prompt = vision_prompts.THINGS.format(question=" ".join(question.split()).replace('"', ""))
        answer = self.analyze_frame(
            frame, reason=QUESTION, custom_prompt=prompt, num_predict=self.answer_tokens["things"], sharp=True
        )
        if answer is None or not ("things" in answer or "held" in answer):
            return None
        listed = answer.get("things")
        return {
            **{name: _words(answer.get(name)) for name in ("held", "detail")},
            "person": without_gender(_words(answer.get("person"))),
            "things": _things(listed if isinstance(listed, list) else []),
        }

    def extract_text_ocr(self, frame: Any, *, languages: Optional[list[str]] = None) -> Optional[str]:
        """The writing in the picture, line by line."""
        prompt = vision_prompts.TEXT + (f" Diller: {', '.join(languages)}." if languages else "")
        answer = self.analyze_frame(frame, reason=QUESTION, custom_prompt=prompt, num_predict=self.answer_tokens["text"])
        text = str(answer["raw_text"]).strip() if answer else ""
        return None if not text or text.upper().rstrip(".") == "YOK" else text

    def describe_person(self, picture: Any) -> Optional[Dict[str, str]]:
        """Age range, expression and clothes of the person in a cut-out picture; only what the lists allow."""
        answer = self.analyze_frame(
            picture, reason=NEW_PERSON, custom_prompt=vision_prompts.PERSON, num_predict=self.answer_tokens["person"]
        )
        if answer is None:
            return None
        age, expression = str(answer.get("age_range") or ""), str(answer.get("expression") or "").lower()
        return {
            "age_range": age if age in vision_prompts.AGES else "",
            "emotion": expression if expression in vision_prompts.EXPRESSIONS else "",
            "clothes": " ".join(str(answer.get("clothes") or "").split()[:8]),
        }

    def get_stats(self) -> Dict[str, Any]:
        return {"model": self.model, "answers": self._answers, "errors": self._errors, "gate": self.gate.status()}


__all__ = ["VisionClient", "encode_picture", "parse_answer", "without_gender"]
