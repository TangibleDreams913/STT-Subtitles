"""Run a streaming ASR engine on a fixture (simulated real time or live loopback).

Examples:
    uv run python experiments/run_engine.py --engine whisper --fixture zh --source sim
    uv run python experiments/run_engine.py --engine sherpa --fixture zh --source sim
    uv run python experiments/run_engine.py --engine whisper --fixture zh --source live

Live mode is hard-locked by audio_common to the user's headphones endpoint
(扬声器 (2- Realtek(R) Audio)); it never plays on EDIFIER M25 or any other output.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf

from audio_common import (
    LoopbackCapture,
    PlaybackSession,
    load_pcm,
    matching_output_device,
    resample,
    resolve_loopback,
)
from engines import SherpaStreamEngine, WhisperStreamEngine

ROOT = Path(__file__).resolve().parents[1]
SR = 16000
CHUNK = 1600  # 100 ms


class ResourceSampler(threading.Thread):
    """Best-effort RSS and whole-GPU memory sampler."""

    def __init__(self, interval: float = 0.5) -> None:
        super().__init__(daemon=True)
        self.interval = interval
        self._stop_event = threading.Event()
        self.rss: list[int] = []
        self.gpu_mib: list[int] = []
        self.cpu_seconds: list[float] = []
        self._proc = psutil.Process()

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.rss.append(self._proc.memory_info().rss)
            except Exception:
                pass
            try:
                cpu_times = self._proc.cpu_times()
                self.cpu_seconds.append(float(cpu_times.user + cpu_times.system))
            except Exception:
                pass
            try:
                result = subprocess.run(
                    [
                        "nvidia-smi",
                        "--query-gpu=memory.used",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                if result.returncode == 0:
                    values = [
                        int(value.strip())
                        for value in result.stdout.splitlines()
                        if value.strip().isdigit()
                    ]
                    if values:
                        self.gpu_mib.append(max(values))
            except Exception:
                pass
            self._stop_event.wait(self.interval)

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=3)


def build_engine(args: argparse.Namespace, language: str):
    if args.engine == "whisper":
        return WhisperStreamEngine(language=language)
    return SherpaStreamEngine(model_variant=args.sherpa_model, num_threads=args.threads)


def stamp(events: list[dict], now: float) -> None:
    for event in events:
        event["mono"] = now


def run_sim(
    engine,
    fixture: dict,
    fixture_key: str,
    language: str,
    out_path: Path,
    sampler: ResourceSampler,
) -> dict:
    audio, sr = load_pcm(fixture["wav"])
    audio16 = resample(audio, sr, SR)
    duration = len(audio16) / SR
    events: list[dict] = []
    busy_seconds = 0.0
    sampler.start()
    t0 = time.monotonic()
    position = 0
    while position < len(audio16):
        end = min(position + CHUNK, len(audio16))
        target_time = t0 + end / SR
        now = time.monotonic()
        if target_time > now:
            time.sleep(target_time - now)
        started = time.monotonic()
        new_events = engine.feed(audio16[position:end])
        busy_seconds += time.monotonic() - started
        now = time.monotonic()
        stamp(new_events, now)
        events.extend(new_events)
        position = end
    started = time.monotonic()
    final_events = engine.finish()
    busy_seconds += time.monotonic() - started
    now = time.monotonic()
    stamp(final_events, now)
    events.extend(final_events)
    wall_seconds = time.monotonic() - t0
    sampler.stop()

    origin = t0
    serialised = []
    for event in events:
        item = {key: value for key, value in event.items() if key != "mono"}
        item["t"] = round(event["mono"] - origin, 3)
        serialised.append(item)
    data = {
        "engine": engine.engine_id,
        "engine_label": engine.label,
        "engine_detail": getattr(engine, "model_variant", None),
        "fixture": fixture_key,
        "language": language,
        "source": "sim",
        "duration": round(duration, 3),
        "events": serialised,
        "meta": {
            "origin": "feed start (= fixture audio time 0)",
            "chunk_ms": CHUNK / SR * 1000,
            "wall_seconds": round(wall_seconds, 2),
            "busy_seconds": round(busy_seconds, 2),
            "compute_rtf": round(busy_seconds / duration, 3),
            "realtime_rtf": round(wall_seconds / duration, 3),
        },
    }
    save_run(data, out_path, sampler, engine, wall_seconds)
    return data


def run_live(
    engine,
    fixture: dict,
    fixture_key: str,
    language: str,
    out_path: Path,
    sampler: ResourceSampler,
    pre_roll: float,
    post_roll: float,
) -> dict:
    device = resolve_loopback("test")
    output_index = matching_output_device(device)
    audio, sr = load_pcm(fixture["wav"])
    duration = len(audio) / sr
    target_frames = int((pre_roll + duration + post_roll) * SR)

    events: list[dict] = []
    captured: list[np.ndarray] = []
    busy_seconds = 0.0
    play_session = PlaybackSession(
        fixture["wav"], output_device_index=output_index, pre_roll=pre_roll
    )
    sampler.start()
    t_capture_start = time.monotonic()
    try:
        play_session.start()
        with LoopbackCapture(device) as capture:
            frames = 0
            while frames < target_frames:
                chunk = capture.read_chunk()
                captured.append(chunk)
                frames += len(chunk)
                started = time.monotonic()
                new_events = engine.feed(chunk)
                busy_seconds += time.monotonic() - started
                now = time.monotonic()
                stamp(new_events, now)
                events.extend(new_events)
        play_session.join(timeout=15)
        if play_session.errors:
            raise play_session.errors[0]
        started = time.monotonic()
        final_events = engine.finish()
        busy_seconds += time.monotonic() - started
        now = time.monotonic()
        stamp(final_events, now)
        events.extend(final_events)
    finally:
        play_session.close()
        sampler.stop()

    origin = play_session.timings.get("start", t_capture_start)
    captured_audio = np.concatenate(captured)[:target_frames]
    capture_path = out_path.with_name(out_path.stem + "_capture.wav")
    sf.write(str(capture_path), np.clip(captured_audio, -1.0, 1.0), SR, subtype="PCM_16")
    wall_seconds = time.monotonic() - origin

    serialised = []
    for event in events:
        item = {key: value for key, value in event.items() if key != "mono"}
        item["t"] = round(event["mono"] - origin, 3)
        serialised.append(item)
    data = {
        "engine": engine.engine_id,
        "engine_label": engine.label,
        "engine_detail": getattr(engine, "model_variant", None),
        "fixture": fixture_key,
        "language": language,
        "source": "live_loopback",
        "duration": round(duration, 3),
        "events": serialised,
        "meta": {
            "origin": "playback start (before first output write)",
            "chunk_ms": CHUNK / SR * 1000,
            "wall_seconds": round(wall_seconds, 2),
            "busy_seconds": round(busy_seconds, 2),
            "compute_rtf": round(busy_seconds / duration, 3),
            "realtime_rtf": round(wall_seconds / duration, 3),
            "device": device.name,
            "output_device_index": output_index,
            "capture_wav": str(capture_path),
            "playback_start_offset_from_capture_start": round(
                play_session.timings.get("start", 0) - t_capture_start, 3
            ),
        },
    }
    save_run(data, out_path, sampler, engine, wall_seconds)
    return data


def save_run(
    data: dict,
    out_path: Path,
    sampler: ResourceSampler,
    engine,
    wall_seconds: float,
) -> None:
    peak_rss_mb = round(max(sampler.rss, default=0) / (1024 * 1024), 1)
    gpu_baseline = sampler.gpu_mib[0] if sampler.gpu_mib else None
    gpu_peak = max(sampler.gpu_mib, default=None)
    cpu_delta = (
        max(sampler.cpu_seconds) - min(sampler.cpu_seconds)
        if len(sampler.cpu_seconds) >= 2
        else 0.0
    )
    data["meta"].update(
        {
            "load_seconds": round(engine.load_seconds, 2),
            "warmup_seconds": round(engine.warmup_seconds, 2),
            "peak_rss_mb": peak_rss_mb,
            "gpu_memory_used_mib_baseline": gpu_baseline,
            "gpu_memory_used_mib_peak": gpu_peak,
            "process_cpu_seconds_delta": round(cpu_delta, 2),
            "cpu_percent_avg_all_cores": round(cpu_delta / max(wall_seconds, 0.001) * 100, 1),
            "sampler_gpu_samples": len(sampler.gpu_mib),
        }
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=["whisper", "sherpa"], required=True)
    parser.add_argument("--fixture", choices=["zh", "en"], required=True)
    parser.add_argument("--source", choices=["sim", "live"], default="sim")
    parser.add_argument("--language", default=None, help="override recognition language (zh/en)")
    parser.add_argument(
        "--sherpa-model", choices=["multi2025", "bilingual2023"], default="multi2025"
    )
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--out", default=None)
    parser.add_argument("--pre-roll", type=float, default=0.8)
    parser.add_argument("--post-roll", type=float, default=1.2)
    args = parser.parse_args()

    fixtures = json.loads((ROOT / "data" / "samples" / "fixtures.json").read_text(encoding="utf-8"))
    fixture = fixtures[args.fixture]
    language = args.language or args.fixture
    if args.out:
        out_path = Path(args.out).resolve()
    else:
        variant = f"_{args.sherpa_model}" if args.engine == "sherpa" else ""
        out_path = ROOT / "data" / "runs" / f"{args.engine}{variant}_{args.fixture}_{args.source}.json"

    engine = build_engine(args, language)
    print(f"[run] engine={engine.label} fixture={args.fixture} source={args.source}", flush=True)
    started = time.monotonic()
    engine.load()
    print(
        f"[run] loaded in {engine.load_seconds:.2f}s, warmup {engine.warmup_seconds:.2f}s "
        f"(total {time.monotonic() - started:.2f}s)",
        flush=True,
    )

    sampler = ResourceSampler()
    if args.source == "sim":
        data = run_sim(engine, fixture, args.fixture, language, out_path, sampler)
    else:
        data = run_live(
            engine,
            fixture,
            args.fixture,
            language,
            out_path,
            sampler,
            args.pre_roll,
            args.post_roll,
        )

    finals = [event for event in data["events"] if event["type"] == "final"]
    partials = [event for event in data["events"] if event["type"] == "partial"]
    print(
        f"[run] done: finals={len(finals)} partials={len(partials)} "
        f"compute_rtf={data['meta']['compute_rtf']} wall={data['meta']['wall_seconds']}s"
    )
    if partials:
        print(f"[run] first partial t={partials[0]['t']}s: {partials[0]['text'][:100]}")
    for i, event in enumerate(finals, 1):
        print(f"[run] final {i} t={event['t']}s: {event['text'][:160]}")
    print(f"[run] saved {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
