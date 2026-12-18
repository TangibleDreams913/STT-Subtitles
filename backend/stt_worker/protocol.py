"""Newline-delimited JSON protocol shared with the Qt client.

Wire format (protocol version 1), one UTF-8 JSON object per line:

    request   {"id": "<non-empty string>", "method": "ping", "params": {...}}
    success   {"id": "<same id>", "ok": true, "result": <any JSON value>}
    failure   {"id": "<same id or null>", "ok": false,
               "error": {"code": "...", "message": "...", "details"?: ...}}
    event     {"event": "<name>", "data": {...}}

The worker emits a ``ready`` event immediately after start-up. Requests are
answered in order; events may appear between responses.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, BinaryIO, Iterator

PROTOCOL_VERSION = 1


class ErrorCode(StrEnum):
    """Stable error codes that clients may match on."""

    INVALID_JSON = "invalid_json"
    INVALID_REQUEST = "invalid_request"
    UNKNOWN_METHOD = "unknown_method"
    INVALID_PARAMS = "invalid_params"
    INTERNAL_ERROR = "internal_error"
    SESSION_BUSY = "session_busy"
    UNSUPPORTED_LANGUAGE = "unsupported_language"
    AUDIO_DEVICE_UNAVAILABLE = "audio_device_unavailable"
    AUDIO_CAPTURE_FAILED = "audio_capture_failed"
    MODEL_UNAVAILABLE = "model_unavailable"
    SESSION_STOP_TIMEOUT = "session_stop_timeout"


@dataclass(frozen=True, slots=True)
class Request:
    """A validated request envelope."""

    id: str
    method: str
    params: dict[str, Any]


class RequestError(Exception):
    """A malformed frame; it can still be answered with an error response."""

    def __init__(self, code: ErrorCode, message: str, *, request_id: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.request_id = request_id


class WorkerError(Exception):
    """A method-level failure raised by a request handler."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def encode(message: dict[str, Any]) -> bytes:
    """Serialize one protocol frame, UTF-8 and compact, with a trailing newline."""

    text = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return (text + "\n").encode("utf-8")


def event(name: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"event": name, "data": data if data is not None else {}}


def success(request_id: str, result: Any) -> dict[str, Any]:
    return {"id": request_id, "ok": True, "result": result}


def failure(
    request_id: str | None,
    code: ErrorCode | str,
    message: str,
    *,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": str(code), "message": message}
    if details is not None:
        error["details"] = details
    return {"id": request_id, "ok": False, "error": error}


def parse_request(raw_line: bytes) -> Request:
    """Validate one raw request line.

    Raises :class:`RequestError` with a ``request_id`` whenever the id itself is
    usable, so the runner can still correlate the error response.
    """

    try:
        text = raw_line.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RequestError(
            ErrorCode.INVALID_JSON, f"request frame is not valid UTF-8: {exc.reason}"
        ) from None

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RequestError(
            ErrorCode.INVALID_JSON, f"request frame is not valid JSON: {exc.msg}"
        ) from None

    if not isinstance(payload, dict):
        raise RequestError(ErrorCode.INVALID_REQUEST, "request frame must be a JSON object")

    raw_id = payload.get("id")
    request_id: str | None = raw_id if isinstance(raw_id, str) and raw_id.strip() else None
    if request_id is None:
        raise RequestError(
            ErrorCode.INVALID_REQUEST, "request 'id' must be a non-empty string"
        )

    method = payload.get("method")
    if not isinstance(method, str) or not method.strip():
        raise RequestError(
            ErrorCode.INVALID_REQUEST, "request 'method' must be a non-empty string",
            request_id=request_id,
        )

    params = payload.get("params", {})
    if not isinstance(params, dict):
        raise RequestError(
            ErrorCode.INVALID_REQUEST, "request 'params' must be a JSON object",
            request_id=request_id,
        )

    return Request(id=request_id, method=method, params=params)


class JsonLineReader:
    """Iterate raw lines from a binary stream (normally stdin.buffer)."""

    def __init__(self, stream: BinaryIO) -> None:
        self._stream = stream

    def __iter__(self) -> Iterator[bytes]:
        for line in self._stream:
            yield line


class JsonLineWriter:
    """Write and flush protocol frames on a binary stream (normally stdout.buffer).

    Thread-safe: request responses and session events originate from different
    threads and must never interleave bytes within a frame.
    """

    def __init__(self, stream: BinaryIO) -> None:
        self._stream = stream
        self._lock = threading.Lock()

    def send(self, message: dict[str, Any]) -> None:
        payload = encode(message)
        with self._lock:
            self._stream.write(payload)
            self._stream.flush()
