"""Assemble per-sentence SAPI clips into timed, playback-ready fixtures.

Outputs:
    data/samples/zh_mixed.wav, data/samples/en.wav      48 kHz mono PCM16
    data/samples/fixtures.json                          sentence text + start/end seconds

The sentence boundaries are derived from the TTS clips with a simple amplitude
gate and fixed pauses; they are used to estimate subtitle latency, not as a
ground-truth phonetic alignment.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "samples" / "raw"
OUT = ROOT / "data" / "samples"

SR = 48000
LEAD_SILENCE = 0.60
GAP = 1.20
TRAIL_SILENCE = 1.20
TARGETS = {"zh": "zh_mixed", "en": "en"}


def trim_sentence(audio: np.ndarray) -> np.ndarray:
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak < 1e-4:
        raise ValueError("TTS clip is silent")
    threshold = max(0.012, peak * 0.03)
    active = np.flatnonzero(np.abs(audio) > threshold)
    if active.size == 0:
        raise ValueError("TTS clip has no active samples")
    pad_pre = int(0.06 * SR)
    pad_post = int(0.12 * SR)
    start = max(0, int(active[0]) - pad_pre)
    end = min(len(audio), int(active[-1]) + pad_post)
    return audio[start:end].astype(np.float32)


def main() -> int:
    manifest = json.loads((RAW / "sentences.json").read_text(encoding="utf-8-sig"))
    OUT.mkdir(parents=True, exist_ok=True)
    fixtures: dict[str, dict] = {}

    for lang, name in TARGETS.items():
        items = [m for m in manifest if m["language"] == lang]
        items.sort(key=lambda m: m["index"])
        if not items:
            print(f"[fixtures] no sentences for {lang}", file=sys.stderr)
            return 1

        chunks: list[np.ndarray] = [np.zeros(int(LEAD_SILENCE * SR), dtype=np.float32)]
        cursor_samples = len(chunks[0])
        sentences = []
        for item in items:
            audio, sr = sf.read(item["wav"], dtype="float32", always_2d=False)
            if sr != SR:
                raise ValueError(f"{item['wav']}: expected {SR} Hz, got {sr}")
            if audio.ndim > 1:
                audio = audio.mean(axis=1)
            seg = trim_sentence(audio)
            start = cursor_samples / SR
            end = (cursor_samples + len(seg)) / SR
            sentences.append({
                "index": len(sentences) + 1,
                "text": item["text"],
                "start": round(start, 3),
                "end": round(end, 3),
            })
            chunks.append(seg)
            gap = np.zeros(int(GAP * SR), dtype=np.float32)
            chunks.append(gap)
            cursor_samples += len(seg) + len(gap)

        chunks.append(np.zeros(int(TRAIL_SILENCE * SR), dtype=np.float32))
        combined = np.concatenate(chunks)
        out_path = OUT / f"{name}.wav"
        sf.write(out_path, combined, SR, subtype="PCM_16")
        fixtures[lang] = {
            "name": name,
            "wav": str(out_path),
            "sampleRate": SR,
            "duration": round(len(combined) / SR, 3),
            "sentences": sentences,
        }
        print(
            f"[fixtures] {out_path.name}: {len(combined) / SR:.1f}s, "
            f"{len(sentences)} sentences, gap {GAP}s"
        )

    out_json = OUT / "fixtures.json"
    out_json.write_text(json.dumps(fixtures, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[fixtures] -> {out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
