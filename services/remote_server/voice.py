"""The robot's own voices on this computer, and voices copied from a recording (XTTS)."""
from __future__ import annotations

import base64
import importlib.util
import io
import logging
from pathlib import Path
import re
import tempfile
import threading
from typing import Any, Dict, List, Literal, Optional
import wave

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
import numpy as np
from pydantic import BaseModel, Field

from modules.voice.speak.services.ema_model import FILES as EMA_FILES
from modules.voice.speak.services.pcm import PCM
from modules.voice.speak.services.tts import TextToSpeech

logger = logging.getLogger("remote_server.voice")

_REPO = Path(__file__).resolve().parents[2]
_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}\.wav")


class Prosody(BaseModel):
    length_scale: Optional[float] = Field(None, ge=0.3, le=3.0)
    noise_scale: Optional[float] = Field(None, ge=0.0, le=2.0)
    noise_w: Optional[float] = Field(None, ge=0.0, le=2.0)


class SpeechRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    engine: Literal["piper", "xtts"] = "piper"  # piper: the voices of the settings, whatever they are made with
    language: Optional[str] = Field(None, max_length=12)
    voice: Optional[str] = Field(None, max_length=80)
    speaker_wav: Optional[str] = Field(None, max_length=90)
    piper: Prosody = Prosody()
    response_format: Literal["wav", "json_base64"] = "wav"


def wav_bytes(sound: PCM) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((sound.channels, 2, sound.samplerate, 0, "NONE", ""))
        whole = sound.data if sound.data.dtype.kind == "i" else np.clip(sound.data, -1.0, 1.0) * 32767
        file.writeframes(whole.astype("<i2").tobytes())
    return out.getvalue()


def _is_here(voice: Dict[str, Any]) -> bool:
    if voice.get("engine") == "ema":
        return all((Path(voice.get("model_dir") or "-") / name).is_file() for name in EMA_FILES)
    return Path(voice.get("model_path") or "-").is_file()


def only_what_is_here(piper: Dict[str, Any]) -> Dict[str, Any]:
    """This computer may have few of the robot's voices; one of them is the usual one then."""
    voices = {name: voice for name, voice in (piper.get("voices") or {}).items() if _is_here(voice)}
    speaks = {language: name for language, name in (piper.get("language_voices") or {}).items() if name in voices}
    usual = piper.get("voice")
    if usual not in voices:
        usual = speaks.get("tr") or next(iter(voices), "")
    return {**piper, "voices": voices, "language_voices": speaks, "voice": usual, "preload_voices": [usual]}


class CopiedVoices:
    """Says something the way a recording sounds. Coqui's model; its licence allows no commercial use."""

    def __init__(self, folder: Path, model: str) -> None:
        self.folder, self._name = folder, model
        self._model: Any = None
        self._lock = threading.Lock()

    @property
    def installed(self) -> bool:
        return importlib.util.find_spec("TTS") is not None

    def samples(self) -> List[str]:
        return sorted(path.stem for path in self.folder.glob("*.wav"))

    def _sample(self, name: str) -> Path:
        name = f"{name.removesuffix('.wav')}.wav"
        path = self.folder / name
        if not _SAFE_NAME.fullmatch(name) or not path.is_file():
            raise HTTPException(404, f"no recording is called {name}")
        return path

    def say(self, text: str, language: str, sample: str) -> bytes:
        if not self.installed:
            raise HTTPException(501, "copied voices need the package coqui-tts")
        recording = self._sample(sample)
        with self._lock, tempfile.TemporaryDirectory() as folder:
            if self._model is None:
                from TTS.api import TTS  # type: ignore[import-not-found]

                self._model = TTS(model_name=self._name)
            out = Path(folder) / "said.wav"
            self._model.tts_to_file(text=text, language=language, speaker_wav=str(recording), file_path=str(out))
            return out.read_bytes()

    def keep(self, name: str, recording: bytes) -> None:
        if not _SAFE_NAME.fullmatch(name):
            raise HTTPException(400, "the name may have letters, digits, - and _ and ends with .wav")
        if recording[:4] != b"RIFF" or recording[8:12] != b"WAVE":
            raise HTTPException(400, "this is not a WAV file")
        self.folder.mkdir(parents=True, exist_ok=True)
        unfinished = self.folder / f"{name}.part"
        unfinished.write_bytes(recording)
        unfinished.replace(self.folder / name)


class Voice:
    def __init__(self, settings: Dict[str, Any], *, speech: Optional[Dict[str, Any]] = None) -> None:
        if speech is None:
            from modules.voice.speak.config_loader import load_config

            speech = load_config()["tts"]
        piper = only_what_is_here(speech.get("piper") or {})
        self._speech = {**speech, "engine": "piper", "remote": {}, "piper": piper}  # the far end speaks itself
        own = settings["voice"]
        self._voices, self._languages = piper["voices"], piper["language_voices"]
        self._copied = CopiedVoices(_REPO / own["samples_dir"], own["copy_model"])
        self._max_sample = int(own["max_sample_mb"] * 1024 * 1024)
        self._speaker: Optional[TextToSpeech] = None
        self._loading = threading.Lock()
        self.router = APIRouter(prefix="/tts", tags=["voice"])
        self.router.add_api_route("/synthesize", self.synthesize, methods=["POST"], response_model=None)
        self.router.add_api_route("/voices/piper", self.voices, methods=["GET"])
        self.router.add_api_route("/voices/xtts", self.samples, methods=["GET"])
        self.router.add_api_route("/voices/xtts/upload", self.upload, methods=["POST"])

    async def close(self) -> None:
        return None

    def speaker(self) -> TextToSpeech:
        """Loaded with the first sentence: a server that only thinks needs no voices."""
        if not self._voices:
            raise HTTPException(503, "no voice is installed here")
        with self._loading:
            if self._speaker is None or not self._speaker.is_available():
                self._speaker = TextToSpeech(self._speech)
            return self._speaker

    def synthesize(self, request: SpeechRequest) -> Response:
        if request.engine == "xtts":
            sound = self._copied.say(request.text, request.language or "tr", request.speaker_wav or "")
        else:
            sound = self._say(request)
        if request.response_format == "json_base64":
            return JSONResponse({"wav_base64": base64.b64encode(sound).decode("ascii")})
        return Response(sound, media_type="audio/wav")

    def _say(self, request: SpeechRequest) -> bytes:
        if request.voice and request.voice not in self._voices:
            raise HTTPException(404, f"no voice is called {request.voice}")
        how: Dict[str, Any] = {"piper": request.piper.model_dump(exclude_none=True)}
        how.update({key: value for key in ("language", "voice") if (value := getattr(request, key))})
        try:
            return wav_bytes(self.speaker().synthesize(request.text, how))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            logger.warning("nothing was said: %s", exc)
            raise HTTPException(503, f"no voice: {exc}") from exc

    def voices(self) -> Dict[str, Any]:
        language = {voice: spoken for spoken, voice in self._languages.items()}
        found = [{"voice_id": name, "language": language.get(name) or ("en" if name == "glados" else "tr"),
                  "quality": str(entry.get("engine") or "piper")} for name, entry in self._voices.items()]
        return {"count": len(found), "voices": found}

    def samples(self) -> Dict[str, Any]:
        found = [{"voice_id": name, "language": "tr"} for name in self._copied.samples()]
        return {"count": len(found), "voices": found}

    def upload(self, file: UploadFile) -> Dict[str, Any]:
        recording = file.file.read(self._max_sample + 1)
        if len(recording) > self._max_sample:
            raise HTTPException(413, f"more than {self._max_sample // 2**20} MB")
        self._copied.keep(file.filename or "", recording)
        return {"ok": True, "filename": file.filename, "bytes": len(recording)}

    def health(self) -> Dict[str, Any]:
        return {"ready": bool(self._voices), "voices": list(self._voices), "copied_voices": self._copied.installed}
