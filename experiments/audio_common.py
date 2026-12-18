"""Audio helpers shared by the Phase B experiments (PyAudioWPatch/WASAPI).

SAFETY: Phase B playback and loopback capture are hard-locked to the user's
headphones endpoint ``2- Realtek(R) Audio``. The user is working at night and
other outputs (in particular the EDIFIER M25 speaker) must never be used for
test playback. Any attempt to select another endpoint raises PermissionError.

The earlier SoundCard backend was probed and found to return silent loopback
data on this machine; PyAudioWPatch works for both playback and loopback.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import pyaudiowpatch as pyaudio
import soundfile as sf
import soxr

TARGET_SR = 16000
CAPTURE_CHUNK_SECONDS = 0.1
ALLOWED_DEVICE_MARKER = "2- Realtek(R) Audio"
# Exact endpoint name for the user's headphones (the Windows default output).
# "Realtek Digital Output (2- Realtek(R) Audio)" also contains the marker but
# is a different S/PDIF endpoint and must stay excluded.
ALLOWED_DEVICE_NAME = "扬声器 (2- Realtek(R) Audio)"


@dataclass(frozen=True)
class LoopbackDevice:
    index: int
    name: str
    sample_rate: int
    channels: int
    is_default: bool
    allowed: bool


def _wasapi_api_index(pa: pyaudio.PyAudio) -> int:
    for i in range(pa.get_host_api_count()):
        if pa.get_host_api_info_by_index(i)["type"] == pyaudio.paWASAPI:
            return i
    raise RuntimeError("WASAPI host API not found")


def list_loopback_devices() -> list[LoopbackDevice]:
    """List real WASAPI loopback endpoints. Listing is read-only and safe."""

    pa = pyaudio.PyAudio()
    try:
        wasapi = _wasapi_api_index(pa)
        try:
            default_index = pa.get_default_wasapi_loopback()["index"]
        except Exception:
            default_index = None
        devices: list[LoopbackDevice] = []
        for i in range(pa.get_device_count()):
            d = pa.get_device_info_by_index(i)
            if (
                d["hostApi"] == wasapi
                and d["maxInputChannels"] > 0
                and d["maxOutputChannels"] == 0
                and "[Loopback]" in d["name"]
            ):
                name = d["name"].replace(" [Loopback]", "").strip()
                devices.append(
                    LoopbackDevice(
                        index=i,
                        name=name,
                        sample_rate=int(round(d["defaultSampleRate"])),
                        channels=int(d["maxInputChannels"]),
                        is_default=(i == default_index),
                        allowed=(name == ALLOWED_DEVICE_NAME),
                    )
                )
        return devices
    finally:
        pa.terminate()


def resolve_loopback(selector: str | None = None) -> LoopbackDevice:
    """Resolve the allowed headphones endpoint; refuse every other endpoint.

    ``None`` / ``""`` / ``"default"`` / ``"test"`` mean the allowed test device,
    NOT the Windows default output. Other selectors may be an index or name only
    for diagnostics; if they do not match the allow-listed device, playback and
    capture are refused.
    """

    devices = list_loopback_devices()
    allowed = [d for d in devices if d.allowed]
    if not allowed:
        raise RuntimeError(
            f"Required test device not found: {ALLOWED_DEVICE_NAME!r}. "
            "Refusing to fall back to another output."
        )

    if selector is None or selector.strip() == "" or selector.strip().lower() in ("default", "test"):
        matches = allowed
    elif selector.strip().isdigit():
        index = int(selector.strip())
        matches = [d for d in devices if d.index == index]
    else:
        wanted = selector.strip().lower()
        matches = [d for d in devices if d.name.lower() == wanted]
        if not matches:
            matches = [d for d in devices if wanted in d.name.lower()]
    if not matches:
        raise ValueError(f"loopback device not found: {selector!r}")
    if len(matches) > 1:
        names = ", ".join(f"[{d.index}] {d.name}" for d in matches)
        raise ValueError(f"loopback selector {selector!r} is ambiguous: {names}")
    device = matches[0]
    if not device.allowed:
        raise PermissionError(
            f"Phase B playback/capture is restricted to {ALLOWED_DEVICE_NAME!r}; "
            f"refusing endpoint [{device.index}] {device.name!r}"
        )
    return device


def matching_output_device(device: LoopbackDevice) -> int:
    """Find the WASAPI render endpoint that has the same name as the loopback."""

    if not device.allowed:
        raise PermissionError(
            f"Playback is restricted to {ALLOWED_DEVICE_NAME!r}; refusing {device.name!r}"
        )
    pa = pyaudio.PyAudio()
    try:
        wasapi = _wasapi_api_index(pa)
        matches: list[int] = []
        for i in range(pa.get_device_count()):
            d = pa.get_device_info_by_index(i)
            if (
                d["hostApi"] == wasapi
                and d["maxOutputChannels"] > 0
                and d["name"].strip() == device.name
            ):
                matches.append(i)
        if not matches:
            raise RuntimeError(f"No matching output endpoint for loopback {device.name!r}")
        if len(matches) > 1:
            raise RuntimeError(f"Multiple output endpoints match {device.name!r}: {matches}")
        return matches[0]
    finally:
        pa.terminate()


class LoopbackCapture:
    """Blocking WASAPI loopback capture, yielding 16 kHz mono float32 chunks."""

    def __init__(self, device: LoopbackDevice, chunk_seconds: float = CAPTURE_CHUNK_SECONDS) -> None:
        if not device.allowed:
            raise PermissionError(
                f"Capture is restricted to {ALLOWED_DEVICE_NAME!r}; refusing {device.name!r}"
            )
        self.device = device
        self.chunk_seconds = chunk_seconds
        self.native_frames = max(1, int(device.sample_rate * chunk_seconds))
        self._pa: pyaudio.PyAudio | None = None
        self._stream = None
        self._remainder = np.zeros(0, dtype=np.float32)

    def __enter__(self) -> "LoopbackCapture":
        self._pa = pyaudio.PyAudio()
        self._stream = self._pa.open(
            format=pyaudio.paFloat32,
            channels=self.device.channels,
            rate=self.device.sample_rate,
            input=True,
            input_device_index=self.device.index,
            frames_per_buffer=self.native_frames,
        )
        return self

    def read_chunk(self) -> np.ndarray:
        """Read ~0.1 s from the device and return 16 kHz mono float32 audio."""

        assert self._stream is not None
        raw = self._stream.read(self.native_frames, exception_on_overflow=False)
        frames = np.frombuffer(raw, dtype=np.float32).reshape(-1, self.device.channels)
        mono = frames.mean(axis=1).astype(np.float32)
        if self.device.sample_rate != TARGET_SR:
            mono = np.asarray(soxr.resample(mono, self.device.sample_rate, TARGET_SR), dtype=np.float32)
        return mono

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._stream is not None:
            try:
                self._stream.stop_stream()
            finally:
                self._stream.close()
                self._stream = None
        if self._pa is not None:
            self._pa.terminate()
            self._pa = None


def load_pcm(path: str | Path) -> tuple[np.ndarray, int]:
    audio, sr = sf.read(str(path), dtype="float32", always_2d=False)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return np.asarray(audio, dtype=np.float32), int(sr)


def resample(audio: np.ndarray, sr: int, target_sr: int = TARGET_SR) -> np.ndarray:
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr == target_sr:
        return audio
    return np.asarray(soxr.resample(audio, sr, target_sr), dtype=np.float32)


def rms_dbfs(audio: np.ndarray) -> float:
    if audio.size == 0:
        return float("-inf")
    rms = float(np.sqrt(np.mean(np.square(audio.astype(np.float64)))))
    return 20.0 * float(np.log10(max(rms, 1e-12)))


class PlaybackSession:
    """Play a WAV to one explicit output endpoint while capture runs.

    Both PortAudio streams are created on the main thread; only the blocking
    ``write`` loop runs in a worker thread. Creating a second PyAudio instance
    inside the worker while capture is active crashed with an access violation
    on this machine, so this ordering matters.
    """

    def __init__(
        self,
        wav_path: str | Path,
        *,
        output_device_index: int,
        pre_roll: float = 0.5,
        on_start: Callable[[float], None] | None = None,
    ) -> None:
        audio, self.sample_rate = load_pcm(wav_path)
        self._stereo = np.stack([audio, audio], axis=1).astype(np.float32).reshape(-1)
        self._pre_roll = pre_roll
        self._on_start = on_start
        self.timings: dict[str, float] = {}
        self.errors: list[BaseException] = []
        self._thread: threading.Thread | None = None
        self._pa = pyaudio.PyAudio()
        self._stream = self._pa.open(
            format=pyaudio.paFloat32,
            channels=2,
            rate=self.sample_rate,
            output=True,
            output_device_index=output_device_index,
            frames_per_buffer=int(self.sample_rate * 0.1),
        )

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="tts-playback", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            time.sleep(self._pre_roll)
            self.timings["start"] = time.monotonic()
            if self._on_start:
                self._on_start(self.timings["start"])
            step = int(self.sample_rate * 0.1) * 2
            for offset in range(0, len(self._stereo), step):
                self._stream.write(self._stereo[offset : offset + step].tobytes())
            self.timings["end"] = time.monotonic()
        except BaseException as exc:  # noqa: BLE001
            self.errors.append(exc)

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def close(self) -> None:
        if self._thread is not None:
            self._thread.join(timeout=5)
        if self._stream is not None:
            try:
                self._stream.stop_stream()
            finally:
                self._stream.close()
                self._stream = None
        if self._pa is not None:
            self._pa.terminate()
            self._pa = None

    def __enter__(self) -> "PlaybackSession":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
