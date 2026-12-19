"""Production Whisper realtime engine (route A selected in Phase B).

Model: faster-whisper large-v3-turbo (CUDA float16, CPU int8 fallback).
Silero VAD (from faster-whisper) segments the capture stream; the active
utterance is re-transcribed periodically for partials and a trailing-silence
endpoint produces a final. Numeric parameters match the Phase B evaluation.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import numpy as np

from .cuda_runtime import enable_cuda_dlls

SR = 16000
MODEL_NAME = "large-v3-turbo"
MODEL_DIR_DEFAULT = Path(__file__).resolve().parents[2] / "data" / "models" / "whisper-large-v3-turbo"

logger = logging.getLogger("stt_worker.asr")


class ModelUnavailableError(RuntimeError):
    """The Whisper model files are missing or could not be loaded."""


class WhisperRuntime:
    """Owns the loaded Whisper model so restarts of a session are fast."""

    def __init__(self, model_dir: str | Path | None = None) -> None:
        env_dir = os.environ.get("STT_MODEL_DIR")
        if model_dir is not None:
            self.model_dir = Path(model_dir)
        elif env_dir:
            self.model_dir = Path(env_dir)
        else:
            self.model_dir = MODEL_DIR_DEFAULT
        self._model = None
        self._vad_options = None
        self._get_speech_timestamps = None
        self._load_lock = threading.Lock()
        self.device = ""
        self.compute_type = ""
        self.load_seconds = 0.0
        self.warmup_seconds = 0.0

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def ensure_loaded(self) -> None:
        if self._model is not None:
            return
        with self._load_lock:
            if self._model is not None:
                return
            self._load()

    def _load(self) -> None:
        model_bin = self.model_dir / "model.bin"
        if not model_bin.is_file():
            raise ModelUnavailableError(
                f"Whisper model files not found in {self.model_dir}; "
                "run experiments/download_models.py or set STT_MODEL_DIR"
            )

        enable_cuda_dlls()
        from faster_whisper import WhisperModel
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        self._vad_options = VadOptions(
            threshold=0.5,
            min_speech_duration_ms=250,
            min_silence_duration_ms=300,
            speech_pad_ms=200,
        )
        self._get_speech_timestamps = get_speech_timestamps

        prefer = os.environ.get("STT_ASR_DEVICE", "auto").strip().lower()
        attempts: list[tuple[str, str]]
        if prefer == "cpu":
            attempts = [("cpu", "int8")]
        elif prefer in ("cuda", "gpu"):
            attempts = [("cuda", "float16")]
        else:
            attempts = [("cuda", "float16"), ("cpu", "int8")]

        last_error: BaseException | None = None
        for device, compute_type in attempts:
            started = time.monotonic()
            try:
                model = WhisperModel(
                    str(self.model_dir), device=device, compute_type=compute_type
                )
                # Warm CUDA kernels/caches with audio unrelated to any session.
                # A warm-up also catches broken CUDA library setups early so the
                # CPU fallback can take over.
                list(
                    model.transcribe(
                        np.zeros(SR, dtype=np.float32),
                        language="en",
                        beam_size=1,
                        best_of=1,
                        temperature=0.0,
                        condition_on_previous_text=False,
                        without_timestamps=True,
                        word_timestamps=False,
                        vad_filter=False,
                    )[0]
                )
                self._model = model
                self.device = device
                self.compute_type = compute_type
                self.load_seconds = time.monotonic() - started
                self.warmup_seconds = 0.0
                logger.info(
                    "Whisper model ready: model=%s device=%s compute_type=%s load_seconds=%.2f",
                    self.model_dir,
                    device,
                    compute_type,
                    self.load_seconds,
                )
                return
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                logger.warning(
                    "Whisper load failed on %s/%s: %s", device, compute_type, exc
                )
        raise ModelUnavailableError(
            f"Could not load Whisper model from {self.model_dir} on GPU or CPU: {last_error}"
        )

    def speech_timestamps(self, audio: np.ndarray) -> list[dict]:
        self.ensure_loaded()
        assert self._get_speech_timestamps is not None and self._vad_options is not None
        return self._get_speech_timestamps(
            audio, self._vad_options, sampling_rate=SR
        )

    def transcribe(self, audio: np.ndarray, *, language: str, partial: bool) -> str:
        text, _detected = self.transcribe_detailed(
            audio, language=language, partial=partial
        )
        return text

    def transcribe_detailed(
        self, audio: np.ndarray, *, language: str, partial: bool
    ) -> tuple[str, str | None]:
        self.ensure_loaded()
        assert self._model is not None
        language_arg = None if language in ("auto", "", None) else language
        segments, info = self._model.transcribe(
            audio,
            language=language_arg,
            beam_size=1 if partial else 5,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
            without_timestamps=True,
            word_timestamps=False,
            vad_filter=False,
        )
        text = clean_text("".join(segment.text for segment in segments))
        detected: str | None = None
        if not partial:
            raw_language = getattr(info, "language", None)
            if isinstance(raw_language, str) and raw_language.strip():
                detected = raw_language.strip().lower()
        return text, detected


def clean_text(text: str) -> str:
    return " ".join(text.split()).strip()


class WhisperStreamEngine:
    """Per-session streaming state machine around a shared WhisperRuntime.

    Emits dicts with ``type`` ("partial" or "final"), ``utteranceId``, ``text``
    and (for partials) an incrementing ``revision``. A final replaces the
    partials carrying the same utteranceId.
    """

    def __init__(
        self,
        runtime: WhisperRuntime,
        *,
        language: str = "auto",
        end_silence_s: float = 0.55,
        merge_gap_s: float = 0.8,
        max_utterance_s: float = 12.0,
        partial_interval_s: float = 0.55,
    ) -> None:
        self.runtime = runtime
        self.language = language
        self.end_silence_samples = int(end_silence_s * SR)
        self.merge_gap_samples = int(merge_gap_s * SR)
        self.max_utterance_samples = int(max_utterance_s * SR)
        self.partial_interval_s = partial_interval_s
        self._reset_state()

    @property
    def device(self) -> str:
        return self.runtime.device

    def _reset_state(self) -> None:
        self._buffer = np.zeros(0, dtype=np.float32)
        self._total_samples = 0
        self._last_partial_time = -1e9
        self._last_partial_text = ""
        self._utterance_id: str | None = None
        self._utterance_seq = 0
        self._revision = 0

    def _begin_utterance(self) -> str:
        if self._utterance_id is None:
            self._utterance_seq += 1
            self._utterance_id = f"u{self._utterance_seq}"
            self._revision = 0
            self._last_partial_text = ""
        return self._utterance_id

    def _end_utterance(self) -> None:
        self._utterance_id = None
        self._revision = 0
        self._last_partial_text = ""

    def _groups(self) -> list[tuple[int, int]]:
        if len(self._buffer) < int(0.25 * SR):
            return []
        timestamps = self.runtime.speech_timestamps(self._buffer)
        if not timestamps:
            return []
        groups: list[list[int]] = []
        for ts in timestamps:
            start, end = int(ts["start"]), int(ts["end"])
            if groups and start - groups[-1][1] <= self.merge_gap_samples:
                groups[-1][1] = max(groups[-1][1], end)
            else:
                groups.append([start, end])
        return [(g[0], g[1]) for g in groups]

    def _transcribe_final(self, audio: np.ndarray) -> tuple[str, str | None]:
        detailed = getattr(self.runtime, "transcribe_detailed", None)
        if detailed is not None:
            return detailed(audio, language=self.language, partial=False)
        return self.runtime.transcribe(audio, language=self.language, partial=False), None

    @staticmethod
    def _final_event(
        utterance_id: str, text: str, language: str | None
    ) -> dict:
        event: dict = {"type": "final", "utteranceId": utterance_id, "text": text}
        if language:
            event["language"] = language
        return event

    def feed(self, chunk: np.ndarray) -> list[dict]:
        events: list[dict] = []
        if chunk.size == 0:
            return events
        self._buffer = np.concatenate(
            [self._buffer, chunk.astype(np.float32, copy=False)]
        )
        self._total_samples += len(chunk)

        while True:
            groups = self._groups()
            if not groups:
                if len(self._buffer) > int(1.0 * SR):
                    self._buffer = self._buffer[-int(0.3 * SR) :]
                break

            start, end = groups[0]
            trailing = len(self._buffer) - end
            duration = end - start
            completed_by_silence = trailing >= self.end_silence_samples
            completed_by_length = duration >= self.max_utterance_samples
            if completed_by_silence or completed_by_length:
                cut = (
                    end
                    if completed_by_silence
                    else min(len(self._buffer), start + self.max_utterance_samples)
                )
                audio_start = max(0, start - int(0.05 * SR))
                audio_end = min(len(self._buffer), cut + int(0.08 * SR))
                utterance_id = self._begin_utterance()
                text, detected = self._transcribe_final(
                    self._buffer[audio_start:audio_end]
                )
                if text:
                    events.append(self._final_event(utterance_id, text, detected))
                self._buffer = self._buffer[cut:]
                self._end_utterance()
                continue

            now = time.monotonic()
            if (
                duration >= int(0.35 * SR)
                and now - self._last_partial_time >= self.partial_interval_s
            ):
                audio_start = max(0, start - int(0.05 * SR))
                text = self.runtime.transcribe(
                    self._buffer[audio_start:], language=self.language, partial=True
                )
                self._last_partial_time = time.monotonic()
                if text and text != self._last_partial_text:
                    utterance_id = self._begin_utterance()
                    self._last_partial_text = text
                    self._revision += 1
                    events.append(
                        {
                            "type": "partial",
                            "utteranceId": utterance_id,
                            "revision": self._revision,
                            "text": text,
                        }
                    )
            if start > int(0.5 * SR):
                drop = start - int(0.15 * SR)
                self._buffer = self._buffer[drop:]
            break
        return events

    def finish(self) -> list[dict]:
        """Flush any remaining speech as finals (called on graceful stop)."""

        events: list[dict] = []
        groups = self._groups()
        if groups:
            for start, end in groups:
                audio_start = max(0, start - int(0.05 * SR))
                audio_end = min(len(self._buffer), end + int(0.08 * SR))
                utterance_id = self._begin_utterance()
                text, detected = self._transcribe_final(
                    self._buffer[audio_start:audio_end]
                )
                if text:
                    events.append(self._final_event(utterance_id, text, detected))
                self._end_utterance()
        elif self._utterance_id is not None and self._last_partial_text:
            events.append(
                self._final_event(
                    self._utterance_id, self._last_partial_text, None
                )
            )
            self._end_utterance()
        self._buffer = np.zeros(0, dtype=np.float32)
        self._last_partial_time = -1e9
        return events
