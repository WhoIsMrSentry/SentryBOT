from __future__ import annotations

import io
import logging
import threading
import time
import weakref
from dataclasses import dataclass
from typing import Dict, Optional

from modules.voice.played_sound import played_sound, resample

from .pcm import PCM

_ACTIVE_PLAYERS: "weakref.WeakSet[AudioPlayer]" = weakref.WeakSet()
_ACTIVE_LOCK = threading.Lock()
_play_stop = threading.Event()
_global_stop_epoch: int = 0
_quiet_until: float = 0.0

try:
    import sounddevice as sd
    import soundfile as sf  # noqa: F401 -- used lazily in play_wav_bytes
except Exception:
    sd = None  # type: ignore
    sf = None  # type: ignore

logger = logging.getLogger("speak.player")


def _cut_the_sound() -> None:
    """End the sound at once, with what already waits in the sound card. Only for the thread that plays:
    two threads that stop the same stream wait for each other, and the sound goes on for seconds."""
    for end in (lambda: sd.get_stream().abort(), sd.stop):
        try:
            end()
        except Exception as exc:
            logger.debug("the sound could not be cut: %s", exc)


def _output_delay_s() -> float:
    """How much later than the call the first sample is heard."""
    try:
        latency = sd.get_stream().latency
        return max(0.0, float(latency[-1] if isinstance(latency, (tuple, list)) else latency))
    except Exception:
        return 0.0


class _StopPlaybackDescriptor:
    """Allow stop_playback() on both AudioPlayer instances and the AudioPlayer class."""

    def __get__(self, instance: Optional["AudioPlayer"], owner: type["AudioPlayer"]):
        if instance is not None:
            return instance._stop_instance
        return owner._stop_all


@dataclass
class OutputConfig:
    device: Optional[str] = None
    samplerate: int = 0  # 0: as the voice was made
    channels: int = 1
    dtype: str = "float32"


class AudioPlayer:
    def __init__(self, cfg: Dict):
        self.cfg = OutputConfig(
            device=cfg.get("device"),
            samplerate=int(cfg.get("samplerate") or 0),
            channels=int(cfg.get("channels", 1)),
            dtype=str(cfg.get("dtype", "float32")),
        )
        self._card_rates: Dict[int, int] = {}
        self._play_lock = threading.Lock()
        self._play_stop = threading.Event()
        with _ACTIVE_LOCK:
            _ACTIVE_PLAYERS.add(self)

    def _stop_instance(self) -> None:
        """Tell the thread that plays to cut the sound; it is woken at once."""
        global _global_stop_epoch
        with _ACTIVE_LOCK:
            _global_stop_epoch += 1
            self._play_stop.set()
            _play_stop.set()

    @classmethod
    def _stop_all(cls) -> None:
        global _global_stop_epoch
        with _ACTIVE_LOCK:
            _global_stop_epoch += 1
            _play_stop.set()
            players = list(_ACTIVE_PLAYERS)
        for p in players:
            p._play_stop.set()

    stop_playback = _StopPlaybackDescriptor()

    @staticmethod
    def keep_quiet(seconds: float) -> None:
        """Play nothing for this long: somebody has the floor. 0 ends it."""
        global _quiet_until
        _quiet_until = time.monotonic() + max(0.0, float(seconds))

    @property
    def is_quiet(self) -> bool:
        return time.monotonic() < _quiet_until

    @property
    def stop_epoch(self) -> int:
        with _ACTIVE_LOCK:
            return _global_stop_epoch

    def clear_stop(self) -> None:
        """Clear both instance and module-global stop flags for a fresh utterance."""
        with _ACTIVE_LOCK:
            self._play_stop.clear()
            _play_stop.clear()

    @property
    def is_stopped(self) -> bool:
        return self._play_stop.is_set() or _play_stop.is_set() or self.is_quiet

    def missing(self) -> str:
        """Why nothing can be heard; empty when the sound has a way out."""
        try:
            self._ensure_backends()
            sd.query_devices(self.cfg.device, "output")
            return ""
        except Exception as exc:
            return str(exc) or type(exc).__name__

    def _ensure_backends(self) -> None:
        if sd is None:
            raise RuntimeError("sounddevice not available. Install with 'pip install sounddevice'.")

    def _rate_for(self, voice_rate: int) -> int:
        """The rate of the voice where the sound card takes it, else the card's own."""
        if voice_rate not in self._card_rates:
            rate = voice_rate
            try:
                sd.check_output_settings(device=self.cfg.device, samplerate=voice_rate, channels=self.cfg.channels)
            except Exception as exc:
                logger.info("The sound card does not take %d Hz: %s", voice_rate, exc)
                try:
                    rate = int(sd.query_devices(self.cfg.device, "output")["default_samplerate"]) or voice_rate
                except Exception:
                    rate = voice_rate
            self._card_rates[voice_rate] = rate
        return self._card_rates[voice_rate]

    def play_blocking(self, pcm: PCM) -> float:
        """Play PCM float32 audio and wait interruptibly via Event.wait."""
        if self.is_quiet:
            return 0.0
        self._ensure_backends()
        import numpy as np

        data = pcm.data
        if data.dtype != np.float32:
            data = data.astype(np.float32)

        in_sr = int(pcm.samplerate or self.cfg.samplerate or 22050)
        play_sr = self.cfg.samplerate or self._rate_for(in_sr)
        if in_sr != play_sr and data.size > 0:
            channels = [data] if data.ndim == 1 else list(data.T)
            data = np.stack([resample(one, in_sr, play_sr) for one in channels], axis=-1).astype(np.float32)
            data = data[:, 0] if pcm.data.ndim == 1 else data

        if data.ndim == 1 and self.cfg.channels == 2:
            data = np.stack([data, data], axis=1)
        elif data.ndim == 2 and data.shape[1] != self.cfg.channels:
            if self.cfg.channels == 1:
                data = data.mean(axis=1).astype(np.float32)
            else:
                data = np.stack([data[:, 0]] * self.cfg.channels, axis=1).astype(np.float32)

        self.clear_stop()
        dur_sec = len(data) / max(1, play_sr)

        with self._play_lock:
            sd.play(data, samplerate=play_sr, device=self.cfg.device, blocking=False)
            started = time.monotonic()
            played_sound().started(data, play_sr, time.time(), delay_s=_output_delay_s())
            end_time = started + dur_sec
            while True:
                remaining = end_time - time.monotonic()
                if remaining <= 0:
                    break
                if self._play_stop.wait(timeout=min(0.05, remaining)) or self.is_stopped:
                    _cut_the_sound()
                    played_sound().stopped(time.time())
                    break
            if not self.is_stopped:
                try:
                    sd.stop()
                except Exception:
                    pass

        dur = max(0.0, time.monotonic() - started)
        if self.is_stopped:
            logger.info("Playback interrupted after %.2fs", dur)
        else:
            logger.info("Played audio: %.2fs @ %d Hz via %s", dur, play_sr, self.cfg.device or "default")
        return dur

    def play_wav_bytes(self, payload: bytes) -> float:
        """Read WAV bytes and play blocking."""
        import soundfile as sf

        f = io.BytesIO(payload)
        data, sr = sf.read(f, dtype="float32")
        ch = 1 if data.ndim == 1 else data.shape[1]
        pcm = PCM(data=data, samplerate=sr, channels=ch)
        return self.play_blocking(pcm)
