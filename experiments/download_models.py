"""Download the evaluation models into data/models/ (gitignored).

Usage:
    uv run python experiments/download_models.py [--only NAME ...]
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from huggingface_hub import snapshot_download

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "data" / "models"

MODELS = {
    "whisper-large-v3-turbo": {
        "repo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        "patterns": ["config.json", "model.bin", "preprocessor_config.json",
                     "tokenizer.json", "vocabulary.json"],
    },
    "sherpa-streaming-zipformer-bilingual-zh-en-2023-02-20": {
        "repo": "csukuangfj/sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20",
        "patterns": ["tokens.txt", "bpe.model", "*-epoch-99-avg-1.int8.onnx"],
    },
    "sherpa-streaming-zipformer-multi-2025-02-10": {
        "repo": "csukuangfj/sherpa-onnx-streaming-zipformer-ar_en_id_ja_ru_th_vi_zh-2025-02-10",
        "patterns": ["tokens.txt", "bpe.model", "*.int8.onnx", "encoder-*.onnx",
                     "decoder-*.onnx", "joiner-*.onnx"],
    },
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*", default=None)
    parser.add_argument("--endpoint", default=None, help="e.g. https://hf-mirror.com")
    args = parser.parse_args()
    if args.endpoint:
        os.environ["HF_ENDPOINT"] = args.endpoint
        # huggingface_hub reads ENDPOINT at import time; re-import for this run.
        import importlib
        import huggingface_hub.constants as constants
        importlib.reload(constants)
        from huggingface_hub import snapshot_download as _download
        download_fn = _download
    else:
        download_fn = snapshot_download

    names = list(MODELS) if not args.only else args.only
    for name in names:
        spec = MODELS[name]
        target = DEST / name
        target.mkdir(parents=True, exist_ok=True)
        print(f"[download] {name} <- {spec['repo']} -> {target}", flush=True)
        try:
            download_fn(
                repo_id=spec["repo"],
                local_dir=str(target),
                allow_patterns=spec["patterns"],
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[download] FAILED {name}: {type(exc).__name__}: {exc}", flush=True)
            return 1
        size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file())
        print(f"[download] OK {name}: {size / 1e6:.1f} MB", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
