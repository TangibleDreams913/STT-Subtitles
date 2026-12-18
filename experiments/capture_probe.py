"""Probe WASAPI loopback capture on the allowed headphones endpoint only.

Playback + capture are restricted to ``2- Realtek(R) Audio`` (see audio_common).

Examples:
    uv run python experiments/capture_probe.py --list
    uv run python experiments/capture_probe.py --device test \
        --play data/samples/zh_mixed.wav --pre-roll 0.8 --post-roll 1.5 \
        --out data/samples/probe/zh_headphones.wav
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from audio_common import (
    ALLOWED_DEVICE_NAME,
    TARGET_SR,
    LoopbackCapture,
    PlaybackSession,
    list_loopback_devices,
    load_pcm,
    matching_output_device,
    resolve_loopback,
    rms_dbfs,
)

ROOT = Path(__file__).resolve().parents[1]


def cmd_list() -> int:
    devices = list_loopback_devices()
    print(f"loopback devices: {len(devices)}")
    print(f"Phase B safety: playback/capture restricted to {ALLOWED_DEVICE_NAME!r}")
    for d in devices:
        flags = []
        if d.is_default:
            flags.append("windows default")
        if d.allowed:
            flags.append("ALLOWED test device")
        suffix = f"  [{', '.join(flags)}]" if flags else ""
        print(f"  [{d.index}] {d.name}  {d.sample_rate} Hz / {d.channels} ch{suffix}")
    try:
        device = resolve_loopback("test")
        print(
            f"selected test device: [{device.index}] {device.name} "
            f"-> output [{matching_output_device(device)}]"
        )
    except Exception as exc:  # noqa: BLE001
        print(f"selected test device error: {type(exc).__name__}: {exc}")
    return 0


def cmd_capture(args: argparse.Namespace) -> int:
    device = resolve_loopback(args.device)
    output_index = matching_output_device(device)
    play_path = Path(args.play).resolve() if args.play else None
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    play_duration = 0.0
    if play_path:
        played, play_sr = load_pcm(play_path)
        play_duration = len(played) / play_sr
        print(f"[probe] capture: [{device.index}] {device.name}  (16 kHz mono output)")
        print(f"[probe] playback -> output endpoint [{output_index}] {device.name}")
        print(f"[probe] source={play_path.name} ({play_duration:.2f}s), pre-roll={args.pre_roll}s")
    else:
        print(f"[probe] capture only: [{device.index}] {device.name}")

    total_seconds = (
        args.seconds
        if args.seconds is not None
        else args.pre_roll + play_duration + args.post_roll
    )
    target_frames = int(total_seconds * TARGET_SR)

    play_session: PlaybackSession | None = None
    if play_path:
        play_session = PlaybackSession(
            play_path, output_device_index=output_index, pre_roll=args.pre_roll
        )
        play_session.start()

    blocks: list[np.ndarray] = []
    frames = 0
    t_capture_start = time.monotonic()
    try:
        with LoopbackCapture(device) as capture:
            while frames < target_frames:
                chunk = capture.read_chunk()
                blocks.append(chunk)
                frames += len(chunk)
    except Exception as exc:  # noqa: BLE001
        print(f"[probe] capture failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        if play_session is not None:
            play_session.join(timeout=10)
            play_session.close()
        return 1
    t_capture_end = time.monotonic()
    timings: dict[str, float] = {}
    errors: list[BaseException] = []
    if play_session is not None:
        play_session.join(timeout=10)
        timings = play_session.timings
        errors = play_session.errors
    if errors:
        print(
            f"[probe] playback failed: {type(errors[0]).__name__}: {errors[0]}",
            file=sys.stderr,
        )
        if play_session is not None:
            play_session.close()
        return 1

    audio = np.concatenate(blocks)[:target_frames]
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    rms = rms_dbfs(audio)
    sf.write(str(out_path), np.clip(audio, -1.0, 1.0), TARGET_SR, subtype="PCM_16")

    summary = {
        "device": {
            "index": device.index,
            "name": device.name,
            "sample_rate": device.sample_rate,
            "channels": device.channels,
            "is_windows_default": device.is_default,
            "allowed": device.allowed,
        },
        "output_device_index": output_index,
        "capture": {
            "frames_16k": int(len(audio)),
            "seconds": round(len(audio) / TARGET_SR, 3),
            "peak": round(peak, 5),
            "rms_dbfs": round(rms, 2),
            "wall_seconds": round(t_capture_end - t_capture_start, 3),
        },
        "playback": {
            "file": str(play_path) if play_path else None,
            "duration": round(play_duration, 3),
            "start_offset_from_capture_start": (
                round(timings["start"] - t_capture_start, 3) if "start" in timings else None
            ),
            "end_offset_from_capture_start": (
                round(timings["end"] - t_capture_start, 3) if "end" in timings else None
            ),
        },
        "out": str(out_path),
    }
    if play_session is not None:
        play_session.close()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if peak < 1e-3 or rms < -65:
        print(
            "[probe] captured audio looks silent — muted endpoint, wrong routing, or no output",
            file=sys.stderr,
        )
        return 2
    print("PROBE_OK")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true", help="list loopback endpoints and exit")
    parser.add_argument(
        "--device",
        default="test",
        help="test (only 2- Realtek(R) Audio is allowed); other endpoints are refused",
    )
    parser.add_argument("--play", default=None, help="WAV to play on the matched headphones output")
    parser.add_argument(
        "--out", default=str(ROOT / "data" / "samples" / "probe" / "capture.wav")
    )
    parser.add_argument("--pre-roll", type=float, default=0.8)
    parser.add_argument("--post-roll", type=float, default=1.5)
    parser.add_argument("--seconds", type=float, default=None, help="capture duration (overrides rolls)")
    args = parser.parse_args()
    try:
        if args.list:
            return cmd_list()
        return cmd_capture(args)
    except PermissionError as exc:
        print(f"[probe] REFUSED: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
