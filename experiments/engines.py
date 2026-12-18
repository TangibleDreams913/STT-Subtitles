"""Two local streaming ASR candidates for the Phase B comparison.

Both engines accept 16 kHz mono float32 chunks and return event dictionaries:
    {"type": "partial" | "final", "text": str}
The runner stamps each returned event with a monotonic timestamp.
"""

from __future__ import annotations

import glob
import re
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "data" / "models"
SR = 16000


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class WhisperStreamEngine:
    """Route A: faster-whisper large-v3-turbo with Silero-VAD endpointing.

    The active utterance is re-transcribed periodically for partials; once a
    trailing-silence endpoint (or max utterance length) is reached, a final is
    decoded (beam 5) and the audio is committed.
    """

    engine_id = "whisper"
    label = "faster-whisper large-v3-turbo + VAD (quasi-realtime)"

    def __init__(
        self,
        *,
        language: str = "zh",
        end_silence_s: float = 0.55,
        merge_gap_s: float = 0.8,
        max_utterance_s: float = 12.0,
        partial_interval_s: float = 0.55,
    ) -> None:
        self.language = language
        self.end_silence_samples = int(end_silence_s * SR)
        self.merge_gap_samples = int(merge_gap_s * SR)
        self.max_utterance_samples = int(max_utterance_s * SR)
        self.partial_interval_s = partial_interval_s
        self._model = None
        self._vad_options = None
        self._get_speech_timestamps = None
        self.load_seconds = 0.0
        self.warmup_seconds = 0.0
        self._reset_state()

    def _reset_state(self) -> None:
        self._buffer = np.zeros(0, dtype=np.float32)
        self._total_samples = 0
        self._last_partial_time = -1e9
        self._last_partial_text = ""

    def load(self) -> None:
        import cuda_bootstrap

        cuda_bootstrap.enable_cuda_dlls()
        from faster_whisper import WhisperModel
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        self._get_speech_timestamps = get_speech_timestamps
        self._vad_options = VadOptions(
            threshold=0.5,
            min_speech_duration_ms=250,
            min_silence_duration_ms=300,
            speech_pad_ms=200,
        )
        started = time.monotonic()
        self._model = WhisperModel(
            str(MODELS / "whisper-large-v3-turbo"), device="cuda", compute_type="float16"
        )
        self.load_seconds = time.monotonic() - started

        # Warm the CUDA kernels / caches so latency numbers reflect streaming,
        # not first-call initialization. The warm-up audio is not from the tests.
        started = time.monotonic()
        self._transcribe(np.zeros(SR, dtype=np.float32), partial=True)
        self.warmup_seconds = time.monotonic() - started

    def _transcribe(self, audio: np.ndarray, *, partial: bool) -> str:
        assert self._model is not None
        language = None if self.language in ("auto", "", None) else self.language
        segments, _info = self._model.transcribe(
            audio,
            language=language,
            beam_size=1 if partial else 5,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
            without_timestamps=True,
            word_timestamps=False,
            vad_filter=False,
        )
        return clean_text("".join(segment.text for segment in segments))

    def _groups(self) -> list[tuple[int, int]]:
        assert self._get_speech_timestamps is not None
        if len(self._buffer) < int(0.25 * SR):
            return []
        timestamps = self._get_speech_timestamps(
            self._buffer, self._vad_options, sampling_rate=SR
        )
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

    def feed(self, chunk: np.ndarray) -> list[dict]:
        events: list[dict] = []
        self._buffer = np.concatenate([self._buffer, chunk.astype(np.float32, copy=False)])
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
                cut = end if completed_by_silence else min(len(self._buffer), start + self.max_utterance_samples)
                audio_start = max(0, start - int(0.05 * SR))
                audio_end = min(len(self._buffer), cut + int(0.08 * SR))
                text = self._transcribe(self._buffer[audio_start:audio_end], partial=False)
                buffer_origin = self._total_samples - len(self._buffer)
                if text:
                    events.append(
                        {
                            "type": "final",
                            "text": text,
                            "audioEnd": round((buffer_origin + cut) / SR, 3),
                        }
                    )
                self._buffer = self._buffer[cut:]
                self._last_partial_text = ""
                self._last_partial_time = -1e9
                continue

            now = time.monotonic()
            if duration >= int(0.35 * SR) and now - self._last_partial_time >= self.partial_interval_s:
                audio_start = max(0, start - int(0.05 * SR))
                text = self._transcribe(self._buffer[audio_start:], partial=True)
                self._last_partial_time = time.monotonic()
                if text and text != self._last_partial_text:
                    self._last_partial_text = text
                    buffer_origin = self._total_samples - len(self._buffer)
                    events.append(
                        {
                            "type": "partial",
                            "text": text,
                            "audioEnd": round((buffer_origin + len(self._buffer)) / SR, 3),
                        }
                    )

            # Bound the buffer by dropping silence well before the active speech.
            if start > int(0.5 * SR):
                drop = start - int(0.15 * SR)
                self._buffer = self._buffer[drop:]
            break
        return events

    def finish(self) -> list[dict]:
        events: list[dict] = []
        groups = self._groups()
        if groups:
            buffer_origin = self._total_samples - len(self._buffer)
            for start, end in groups:
                audio_start = max(0, start - int(0.05 * SR))
                audio_end = min(len(self._buffer), end + int(0.08 * SR))
                text = self._transcribe(self._buffer[audio_start:audio_end], partial=False)
                if text:
                    events.append(
                        {
                            "type": "final",
                            "text": text,
                            "audioEnd": round((buffer_origin + end) / SR, 3),
                        }
                    )
        self._buffer = np.zeros(0, dtype=np.float32)
        self._last_partial_text = ""
        return events


SHERPA_MODELS = {
    "multi2025": "sherpa-streaming-zipformer-multi-2025-02-10",
    "bilingual2023": "sherpa-streaming-zipformer-bilingual-zh-en-2023-02-20",
}


class SherpaStreamEngine:
    """Route B: sherpa-onnx native streaming Zipformer transducer."""

    engine_id = "sherpa"
    label = "sherpa-onnx streaming Zipformer"

    def __init__(
        self,
        *,
        model_variant: str = "multi2025",
        num_threads: int = 4,
        endpoint_silence_s: float = 0.7,
        rule1_silence_s: float = 2.4,
        rule3_utterance_s: float = 20.0,
    ) -> None:
        self.model_variant = model_variant
        self.num_threads = num_threads
        self.endpoint_silence_s = endpoint_silence_s
        self.rule1_silence_s = rule1_silence_s
        self.rule3_utterance_s = rule3_utterance_s
        self._recognizer = None
        self._stream = None
        self._last_text = ""
        self.load_seconds = 0.0
        self.warmup_seconds = 0.0

    def _paths(self) -> tuple[str, str, str, str]:
        folder = MODELS / SHERPA_MODELS[self.model_variant]

        def pick(prefix: str) -> str:
            all_files = sorted(glob.glob(str(folder / f"{prefix}*.onnx")))
            int8 = [f for f in all_files if ".int8." in f]
            if not int8 and not all_files:
                raise FileNotFoundError(f"No {prefix}*.onnx in {folder}")
            return (int8 or all_files)[0]

        return (
            str(folder / "tokens.txt"),
            pick("encoder"),
            pick("decoder"),
            pick("joiner"),
        )

    def load(self) -> None:
        import sherpa_onnx

        tokens, encoder, decoder, joiner = self._paths()
        started = time.monotonic()
        self._recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=tokens,
            encoder=encoder,
            decoder=decoder,
            joiner=joiner,
            num_threads=self.num_threads,
            sample_rate=SR,
            feature_dim=80,
            enable_endpoint_detection=True,
            rule1_min_trailing_silence=self.rule1_silence_s,
            rule2_min_trailing_silence=self.endpoint_silence_s,
            rule3_min_utterance_length=self.rule3_utterance_s,
        )
        self.load_seconds = time.monotonic() - started
        # Warm up with a separate throwaway stream; does not emit events.
        started = time.monotonic()
        warm_stream = self._recognizer.create_stream()
        warm_stream.accept_waveform(SR, np.zeros(int(0.6 * SR), dtype=np.float32))
        while self._recognizer.is_ready(warm_stream):
            self._recognizer.decode_stream(warm_stream)
        self._recognizer.reset(warm_stream)
        self.warmup_seconds = time.monotonic() - started
        self._stream = self._recognizer.create_stream()
        self._last_text = ""

    def feed(self, chunk: np.ndarray) -> list[dict]:
        assert self._recognizer is not None and self._stream is not None
        events: list[dict] = []
        self._stream.accept_waveform(SR, chunk.astype(np.float32, copy=False))
        while self._recognizer.is_ready(self._stream):
            self._recognizer.decode_stream(self._stream)
        text = clean_text(self._recognizer.get_result(self._stream))
        if text and text != self._last_text:
            events.append({"type": "partial", "text": text})
            self._last_text = text
        if self._recognizer.is_endpoint(self._stream):
            if text:
                events.append({"type": "final", "text": text})
            self._recognizer.reset(self._stream)
            self._last_text = ""
        return events

    def finish(self) -> list[dict]:
        assert self._recognizer is not None and self._stream is not None
        events: list[dict] = []
        text = clean_text(self._recognizer.get_result(self._stream))
        if text and text != self._last_text:
            events.append({"type": "partial", "text": text})
        if text:
            events.append({"type": "final", "text": text})
        self._recognizer.reset(self._stream)
        self._last_text = ""
        return events
