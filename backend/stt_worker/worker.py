"""Request dispatcher and main loop for the STT Subtitles sidecar."""

from __future__ import annotations

import logging
import os
import platform
import sys
from typing import Any, Callable

from . import __version__
from .asr_whisper import MODEL_NAME, WhisperRuntime, WhisperStreamEngine
from .audio import (
    AudioError,
    DeviceUnavailableError,
    list_loopback_devices,
    select_loopback_device,
)
from .languages import (
    UnsupportedLanguageError,
    list_languages,
    normalize_language,
)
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
from .session import (
    SessionBusyError,
    SessionManager,
    SessionStopTimeoutError,
)

MethodHandler = Callable[[dict[str, Any]], Any]
logger = logging.getLogger("stt_worker")


def _create_whisper_engine(runtime: WhisperRuntime, language: str) -> WhisperStreamEngine:
    """Load the model in the session thread before audio capture starts."""

    runtime.ensure_loaded()
    return WhisperStreamEngine(runtime, language=language)


class Worker:
    """Implements the protocol methods.

    Dependencies are injectable so the session state machine and protocol
    mapping can be unit-tested without loading a model or opening audio.
    """

    def __init__(
        self,
        *,
        session_manager: Any | None = None,
        device_lister: Callable[[], list] | None = None,
        device_selector: Callable[..., Any] | None = None,
    ) -> None:
        self._stop_requested = False
        self._after_response: Callable[[], None] | None = None
        self._event_sink: Callable[[str, dict[str, Any]], None] | None = None
        self._device_lister = device_lister or list_loopback_devices
        self._device_selector = device_selector or select_loopback_device

        if session_manager is None:
            runtime = WhisperRuntime()
            session_manager = SessionManager(
                emit_event=self._emit_event,
                engine_factory=lambda language: _create_whisper_engine(runtime, language),
            )
        self._session_manager = session_manager

        self._methods: dict[str, MethodHandler] = {
            "ping": self.ping,
            "capabilities": self.capabilities,
            "audio.listDevices": self.audio_list_devices,
            "session.start": self.session_start,
            "session.stop": self.session_stop,
            "shutdown": self.shutdown,
        }

    @property
    def stop_requested(self) -> bool:
        return self._stop_requested

    def set_event_sink(self, sink: Callable[[str, dict[str, Any]], None]) -> None:
        self._event_sink = sink

    def _emit_event(self, name: str, data: dict[str, Any]) -> None:
        sink = self._event_sink
        if sink is not None:
            sink(name, data)

    def take_after_response(self) -> Callable[[], None] | None:
        callback = self._after_response
        self._after_response = None
        return callback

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
                "asr": {
                    "status": "available",
                    "engine": "faster-whisper",
                    "model": MODEL_NAME,
                    "languages": list_languages(),
                    "defaultLanguage": "auto",
                },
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

    def audio_list_devices(self, _params: dict[str, Any]) -> dict[str, Any]:
        try:
            devices = self._device_lister()
        except Exception as exc:  # noqa: BLE001
            logger.exception("audio.listDevices failed")
            raise WorkerError(
                ErrorCode.INTERNAL_ERROR, f"failed to list loopback devices: {exc}"
            ) from exc
        default_index = next((d.index for d in devices if d.is_default), None)
        return {
            "devices": [d.to_dict() for d in devices],
            "defaultIndex": default_index,
        }

    def session_start(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            language = normalize_language(params.get("language"))
        except UnsupportedLanguageError as exc:
            raise WorkerError(ErrorCode.UNSUPPORTED_LANGUAGE, str(exc)) from exc

        raw_index = params.get("deviceIndex")
        raw_name = params.get("deviceName")
        if raw_index is not None and (
            not isinstance(raw_index, int) or isinstance(raw_index, bool)
        ):
            raise WorkerError(ErrorCode.INVALID_PARAMS, "deviceIndex must be an integer")
        if raw_name is not None and not isinstance(raw_name, str):
            raise WorkerError(ErrorCode.INVALID_PARAMS, "deviceName must be a string")

        try:
            device = self._device_selector(index=raw_index, name=raw_name)
        except DeviceUnavailableError as exc:
            raise WorkerError(ErrorCode.AUDIO_DEVICE_UNAVAILABLE, str(exc)) from exc
        except AudioError as exc:
            raise WorkerError(ErrorCode.INTERNAL_ERROR, str(exc)) from exc

        try:
            session = self._session_manager.create_session(device, language)
        except SessionBusyError as exc:
            raise WorkerError(ErrorCode.SESSION_BUSY, str(exc)) from exc

        # The thread is started by run_worker after the success response has
        # been written, guaranteeing that the sessionId is known before any
        # session.state / subtitle event arrives.
        self._after_response = session.start
        return {
            "accepted": True,
            "sessionId": session.session_id,
            "state": "starting",
        }

    def session_stop(self, _params: dict[str, Any]) -> dict[str, Any]:
        try:
            was_running = self._session_manager.stop(timeout=5.0)
        except SessionStopTimeoutError as exc:
            raise WorkerError(ErrorCode.SESSION_STOP_TIMEOUT, str(exc)) from exc
        return {"stopped": True, "wasRunning": bool(was_running)}

    def shutdown(self, _params: dict[str, Any]) -> dict[str, Any]:
        try:
            self._session_manager.stop(timeout=5.0)
        except Exception:  # noqa: BLE001
            logger.exception("failed to stop session during shutdown")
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
    worker.set_event_sink(lambda name, data: writer.send(event(name, data)))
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
        callback = worker.take_after_response()
        if callback is not None:
            callback()
        if worker.stop_requested:
            log.info("shutdown requested; exiting")
            break

    return 0
