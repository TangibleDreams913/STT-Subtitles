"""Entry point: ``python -m stt_worker``."""

from __future__ import annotations

import logging
import os
import sys

from .protocol import JsonLineReader, JsonLineWriter
from .worker import Worker, run_worker


def _configure_stdio() -> None:
    # Protocol frames are always UTF-8. Logging goes to stderr only; never print
    # to stdout outside the protocol writer.
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")


def main() -> int:
    _configure_stdio()
    level_name = os.environ.get("STT_WORKER_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s [stt_worker] %(message)s",
    )
    # third-party libraries can be chatty at INFO; keep worker stderr readable.
    for noisy in ("faster_whisper", "huggingface_hub", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    logger = logging.getLogger("stt_worker")

    reader = JsonLineReader(sys.stdin.buffer)
    writer = JsonLineWriter(sys.stdout.buffer)
    worker = Worker()

    try:
        return run_worker(worker, reader, writer, logger)
    except KeyboardInterrupt:
        logger.info("interrupted; exiting")
        return 0
    except BrokenPipeError:
        # The Qt client went away before we could answer; nothing left to do.
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
