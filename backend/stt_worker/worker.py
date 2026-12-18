"""Request dispatcher and main loop for the STT Subtitles sidecar."""

from __future__ import annotations

import logging
import os
import platform
import sys
from typing import Any, Callable

from . import __version__
from .protocol import (
    PROTOCOL_VERSION,
    ErrorCode,
    JsonLineReader,
    JsonLineWriter,
    Request,
    RequestError,
    WorkerError,
    event,
    failure,
    parse_request,
    success,
)

MethodHandler = Callable[[dict[str, Any]], Any]


class Worker:
    """Implements the protocol methods that exist in the framework stage.

    ASR and translation methods are deliberately absent for now; ``capabilities``
    advertises them as ``planned`` so the UI and tests can rely on the shape.
    """

    def __init__(self) -> None:
        self._stop_requested = False
        self._methods: dict[str, MethodHandler] = {
            "ping": self.ping,
            "capabilities": self.capabilities,
            "shutdown": self.shutdown,
        }

    @property
    def stop_requested(self) -> bool:
        return self._stop_requested

    def ready_payload(self) -> dict[str, Any]:
        return {
            "protocol": PROTOCOL_VERSION,
            "workerVersion": __version__,
            "pid": os.getpid(),
            "pythonVersion": platform.python_version(),
        }

    def capabilities(self, _params: dict[str, Any]) -> dict[str, Any]:
        return {
            "protocol": PROTOCOL_VERSION,
            "workerVersion": __version__,
            "pythonVersion": platform.python_version(),
            "platform": sys.platform,
            "engines": {
                "asr": {"status": "planned", "engine": "faster-whisper"},
                "translation": {
                    "status": "planned",
                    "engines": [
                        {
                            "id": "ollama",
                            "label": "Ollama 大模型翻译",
                            "status": "planned",
                        },
                        {
                            "id": "local",
                            "label": "本地引擎翻译（预留）",
                            "status": "planned",
                        },
                    ],
                },
            },
        }

    def ping(self, _params: dict[str, Any]) -> dict[str, Any]:
        return {
            "pong": True,
            "protocol": PROTOCOL_VERSION,
            "workerVersion": __version__,
        }

    def shutdown(self, _params: dict[str, Any]) -> dict[str, Any]:
        self._stop_requested = True
        return {"stopping": True}

    def dispatch(self, request: Request) -> Any:
        handler = self._methods.get(request.method)
        if handler is None:
            raise WorkerError(
                ErrorCode.UNKNOWN_METHOD, f"unknown method: {request.method}"
            )
        return handler(request.params)


def run_worker(
    worker: Worker,
    reader: JsonLineReader,
    writer: JsonLineWriter,
    logger: logging.Logger | None = None,
) -> int:
    """Emit ``ready`` and serve requests until shutdown or EOF."""

    log = logger or logging.getLogger("stt_worker")
    writer.send(event("ready", worker.ready_payload()))
    log.info("worker ready pid=%s protocol=%s version=%s", os.getpid(), PROTOCOL_VERSION, __version__)

    for raw_line in reader:
        if not raw_line.strip():
            continue

        try:
            request = parse_request(raw_line)
        except RequestError as exc:
            log.warning("bad request: %s", exc.message)
            writer.send(failure(exc.request_id, exc.code, exc.message))
            continue

        log.debug("request id=%s method=%s", request.id, request.method)
        try:
            result = worker.dispatch(request)
        except WorkerError as exc:
            log.warning("method %s failed: %s", request.method, exc.message)
            writer.send(failure(request.id, exc.code, exc.message))
            continue
        except Exception:  # never let one bad request kill the sidecar
            log.exception("unhandled error in method %s", request.method)
            writer.send(
                failure(
                    request.id,
                    ErrorCode.INTERNAL_ERROR,
                    "internal worker error; see worker stderr for details",
                )
            )
            continue

        writer.send(success(request.id, result))
        if worker.stop_requested:
            log.info("shutdown requested; exiting")
            break

    return 0
