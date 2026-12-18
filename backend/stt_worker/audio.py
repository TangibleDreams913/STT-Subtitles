"""WASAPI loopback capture for the production sidecar.

Only system *playback* endpoints are captured. No microphone endpoint is ever
selected. Playback for tests/acceptance is handled by the experiment helpers,
not by this module.
"""

from __future__ import annotations

import logging
import queue
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyaudiowpatch as pyaudio
import soxr

TARGET_SR = 16000
CHUNK_SECONDS = 0.1

logger = logging.getLogger("stt_worker.audio")


class AudioError(RuntimeError):
    """Base class for audio capture failures."""


class DeviceUnavailableError(AudioError):
    """The selected loopback endpoint does not exist, cannot be opened, or drifted."""


class CaptureError(AudioError):
    """An error occurred while capturing from an already opened endpoint."""


@dataclass(frozen=True, slots=True)
class LoopbackDevice:
    index: int
    name: str
    sample_rate: int
    channels: int
    is_default: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "isDefault": self.is_default,
            "sampleRate": self.sample_rate,
            "channels": self.channels,
        }


def _wasapi_api_index(pa: pyaudio.PyAudio) -> int:
    for i in range(pa.get_host_api_count()):
        if pa.get_host_api_info_by_index(i)["type"] == pyaudio.paWASAPI:
            return i
    raise AudioError("WASAPI host API not found")


def list_loopback_devices() -> list[LoopbackDevice]:
    """Enumerate real WASAPI loopback input endpoints (not microphones)."""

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
                    )
                )
        return devices
    except AudioError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise AudioError(f"failed to enumerate WASAPI loopback devices: {exc}") from exc
    finally:
        pa.terminate()


def select_loopback_device(
    *, index: int | None = None, name: str | None = None
) -> LoopbackDevice:
    """Resolve a loopback device from an index and/or exact display name."""

    devices = list_loopback_devices()
    if not devices:
        raise DeviceUnavailableError("no WASAPI loopback output devices are available")

    if index is None and name is None:
        default = next((d for d in devices if d.is_default), None)
        if default is None:
            raise DeviceUnavailableError("no default loopback output device is available")
        return default

    if index is not None:
        match = next((d for d in devices if d.index == index), None)
        if match is None:
            raise DeviceUnavailableError(
                f"loopback device index {index} is not available (the list may have changed)"
            )
        if name is not None and match.name != name:
            raise DeviceUnavailableError(
                f"loopback device mismatch: index {index} is {match.name!r}, not {name!r}"
            )
        return match

    matches = [d for d in devices if d.name == name]
    if not matches:
        raise DeviceUnavailableError(f"loopback device not found: {name!r}")
    if len(matches) > 1:
        indexes = ", ".join(str(d.index) for d in matches)
        raise DeviceUnavailableError(
            f"loopback device name {name!r} is ambiguous (indexes: {indexes})"
        )
    return matches[0]


class LoopbackCapture:
    """Callback-based WASAPI loopback capture returning 16 kHz mono float32 chunks.

    PyAudio's blocking ``read`` may wait indefinitely when no audio is playing
    (WASAPI loopback can stop delivering packets while the endpoint is silent).
    A PortAudio callback fills a bounded queue instead; ``read_chunk`` waits with
    a timeout and returns ``None`` when idle, so a session can notice a stop
    request promptly even during long silence.
    """

    def __init__(self, device: LoopbackDevice, chunk_seconds: float = CHUNK_SECONDS) -> None:
        self.device = device
        self.chunk_seconds = chunk_seconds
        self.native_frames = max(1, int(device.sample_rate * chunk_seconds))
        self._pa: pyaudio.PyAudio | None = None
        self._stream = None
        self._queue: queue.Queue[bytes] = queue.Queue(maxsize=200)
        self._closed = False

    def _callback(self, in_data, frame_count, time_info, status):
        # Runs on PortAudio's thread: only enqueue bytes, never block or do DSP.
        if in_data:
            try:
                self._queue.put_nowait(in_data)
            except queue.Full:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._queue.put_nowait(in_data)
                except queue.Full:
                    pass
        return (None, pyaudio.paContinue)

    def __enter__(self) -> "LoopbackCapture":
        pa = pyaudio.PyAudio()
        try:
            stream = pa.open(
                format=pyaudio.paFloat32,
                channels=self.device.channels,
                rate=self.device.sample_rate,
                input=True,
                input_device_index=self.device.index,
                frames_per_buffer=self.native_frames,
                stream_callback=self._callback,
            )
        except Exception as exc:  # noqa: BLE001
            pa.terminate()
            raise DeviceUnavailableError(
                f"cannot open loopback device [{self.device.index}] {self.device.name!r}: {exc}"
            ) from exc
        self._pa = pa
        self._stream = stream
        self._closed = False
        return self

    def read_chunk(self, timeout: float = 0.25) -> np.ndarray | None:
        """Return the next 16 kHz mono chunk, or None if the endpoint is silent.

        A timeout of ~0.25s keeps session stop responsive while still allowing
        capture to tick when no audio is being rendered.
        """

        if self._stream is None or self._closed:
            raise CaptureError("capture stream is not open")
        try:
            raw = self._queue.get(timeout=timeout)
        except queue.Empty:
            return None
        try:
            frames = np.frombuffer(raw, dtype=np.float32).reshape(-1, self.device.channels)
        except ValueError as exc:
            raise CaptureError(f"loopback capture returned malformed audio: {exc}") from exc
        mono = frames.mean(axis=1).astype(np.float32)
        if self.device.sample_rate != TARGET_SR:
            mono = np.asarray(
                soxr.resample(mono, self.device.sample_rate, TARGET_SR), dtype=np.float32
            )
        return mono

    def __exit__(self, exc_type, exc, tb) -> None:
        self._closed = True
        if self._stream is not None:
            try:
                if self._stream.is_active():
                    self._stream.stop_stream()
            except Exception:  # noqa: BLE001
                logger.debug("stop_stream failed during cleanup", exc_info=True)
            finally:
                try:
                    self._stream.close()
                except Exception:  # noqa: BLE001
                    logger.debug("stream close failed during cleanup", exc_info=True)
                self._stream = None
        if self._pa is not None:
            try:
                self._pa.terminate()
            finally:
                self._pa = None
