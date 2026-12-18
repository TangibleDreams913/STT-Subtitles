"""Play a WAV fixture on the user's headphones for C++ probe acceptance.

Uses the same hard allow-list as audio_common: only ``扬声器 (2- Realtek(R)
Audio)`` may be used. Never plays on EDIFIER M25 or any other endpoint.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from audio_common import (
    ALLOWED_DEVICE_NAME,
    PlaybackSession,
    load_pcm,
    matching_output_device,
    resolve_loopback,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", choices=["zh", "en"], default="zh")
    parser.add_argument("--delay", type=float, default=0.0, help="extra delay before playback starts")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    fixtures = __import__("json").loads(
        (root / "data" / "samples" / "fixtures.json").read_text(encoding="utf-8")
    )
    wav = Path(fixtures[args.fixture]["wav"])
    duration = len(load_pcm(wav)[0]) / load_pcm(wav)[1]
    device = resolve_loopback("test")
    assert device.name == ALLOWED_DEVICE_NAME
    output_index = matching_output_device(device)
    session = PlaybackSession(wav, output_device_index=output_index, pre_roll=args.delay)
    print(f"[play] {wav.name} -> [{output_index}] {device.name} ({duration:.2f}s)", flush=True)
    session.start()
    session.join(timeout=duration + args.delay + 15)
    if session.errors:
        print(f"[play] error: {session.errors[0]}", file=sys.stderr)
        session.close()
        return 1
    session.close()
    print("PLAY_FIXTURE_OK", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
