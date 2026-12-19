from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

import pytest

from stt_worker.languages import UnsupportedLanguageError
from stt_worker.translation import (
    DEFAULT_OLLAMA_URL,
    ERR_MODEL_REQUIRED,
    ERR_TARGET_REQUIRED,
    OllamaTranslator,
    TranslationConfig,
    TranslationConfigError,
    TranslationFailedError,
    TranslationModelNotFoundError,
    TranslationQueue,
    TranslationTimeoutError,
    TranslationUnavailableError,
    clean_translation,
    parse_translation_config,
)


class EventCollector:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self.events: list[tuple[str, dict[str, Any]]] = []

    def emit(self, name: str, data: dict[str, Any]) -> None:
        with self._cond:
            self.events.append((name, dict(data)))
            self._cond.notify_all()

    def snapshot(self) -> list[tuple[str, dict[str, Any]]]:
        with self._cond:
            return list(self.events)

    def wait_for(self, predicate, timeout: float = 3.0):
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                for item in self.events:
                    if predicate(item):
                        return item
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AssertionError(f"timed out waiting for event; got {self.events!r}")
                self._cond.wait(remaining)


class FakeTranslator:
    name = "fake"

    def __init__(self, fn: Callable | None = None, delay: float = 0.0) -> None:
        self.fn = fn
        self.delay = delay
        self.calls: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def translate(self, text: str, *, source_language: str, target_language: str, model: str) -> str:
        with self._lock:
            self.calls.append(
                {
                    "text": text,
                    "source_language": source_language,
                    "target_language": target_language,
                    "model": model,
                }
            )
            call_number = len(self.calls)
        if self.delay:
            time.sleep(self.delay)
        if self.fn is not None:
            return self.fn(text, source_language, target_language, model, call_number)
        return f"{target_language}:{text}"

    @property
    def call_count(self) -> int:
        with self._lock:
            return len(self.calls)


def make_queue(
    collector: EventCollector,
    translator: FakeTranslator,
    *,
    model: str = "fake-model",
    target_language: str = "auto",
    max_retries: int = 1,
    retry_delay_s: float = 0.0,
    shutdown_grace_s: float = 1.0,
) -> TranslationQueue:
    config = TranslationConfig(
        enabled=True,
        engine="ollama",
        model=model,
        target_language=target_language,
        url="http://127.0.0.1:11434",
    )
    return TranslationQueue(
        session_id="s1",
        config=config,
        emit_event=collector.emit,
        translator=translator,
        max_retries=max_retries,
        retry_delay_s=retry_delay_s,
        shutdown_grace_s=shutdown_grace_s,
    )


def test_parse_translation_config() -> None:
    assert parse_translation_config(None) is None
    assert parse_translation_config({"enabled": False}) is None

    defaults = parse_translation_config({"model": " llama3.2:3b "})
    assert defaults is not None
    assert defaults.enabled is True
    assert defaults.engine == "ollama"
    assert defaults.model == "llama3.2:3b"
    assert defaults.target_language == "auto"
    assert defaults.url == DEFAULT_OLLAMA_URL

    explicit = parse_translation_config(
        {"model": "m", "targetLanguage": "JA", "url": "http://127.0.0.1:9999/"}
    )
    assert explicit is not None
    assert explicit.target_language == "ja"
    assert explicit.url == "http://127.0.0.1:9999"

    for bad in (
        "not-an-object",
        {"enabled": "yes"},
        {"enabled": True, "engine": "other"},
        {"enabled": True, "model": 123},
        {"enabled": True, "url": "ftp://127.0.0.1:11434"},
        {"enabled": True, "url": "file:///tmp/x"},
        {"enabled": True, "url": 123},
    ):
        with pytest.raises(TranslationConfigError):
            parse_translation_config(bad)

    with pytest.raises(UnsupportedLanguageError):
        parse_translation_config({"enabled": True, "targetLanguage": "xx"})


def test_clean_translation() -> None:
    assert clean_translation('  "Hello   world"  ') == "Hello world"
    assert clean_translation("“你好”") == "你好"
    assert clean_translation("`ok`") == "ok"
    assert clean_translation("  a\n b  ") == "a b"


def test_queue_order_dedupe_and_events() -> None:
    collector = EventCollector()
    translator = FakeTranslator()
    queue = make_queue(collector, translator)
    queue.start()
    try:
        queue.submit("u1", "Hello world", "zh")
        queue.submit("u2", "Second sentence", "zh")
        queue.submit("u3", "Hello world", "zh")
        collector.wait_for(
            lambda item: item[0] == "translation.final" and item[1]["utteranceId"] == "u3"
        )
    finally:
        assert queue.stop(1.0) is True

    finals = [data for name, data in collector.snapshot() if name == "translation.final"]
    assert [item["utteranceId"] for item in finals] == ["u1", "u2", "u3"]
    assert [item["text"] for item in finals] == ["en:Hello world", "en:Second sentence", "en:Hello world"]
    assert [item["cached"] for item in finals] == [False, False, True]
    assert all(item["sessionId"] == "s1" for item in finals)
    assert all(item["sourceLanguage"] == "zh" and item["targetLanguage"] == "en" for item in finals)
    assert all(item["model"] == "fake-model" and item["engine"] == "ollama" for item in finals)
    for item in finals:
        for timing_key in ("latencyMs", "queueWaitMs", "serviceMs"):
            assert isinstance(item[timing_key], int) and item[timing_key] >= 0
        assert item["latencyMs"] >= item["serviceMs"]
    assert translator.call_count == 2
    assert not any(name == "translation.error" for name, _ in collector.snapshot())


def test_queue_retries_retryable_error_then_succeeds() -> None:
    collector = EventCollector()

    def flaky(text, source, target, model, call_number):
        if call_number == 1:
            raise TranslationUnavailableError("temporary outage")
        return "recovered"

    translator = FakeTranslator(flaky)
    queue = make_queue(collector, translator, retry_delay_s=0.0)
    queue.start()
    try:
        queue.submit("u1", "hello", "zh")
        collector.wait_for(lambda item: item[0] == "translation.final")
    finally:
        assert queue.stop(1.0) is True
    assert translator.call_count == 2
    finals = [data for name, data in collector.snapshot() if name == "translation.final"]
    assert finals[0]["text"] == "recovered"
    assert not any(name == "translation.error" for name, _ in collector.snapshot())


def test_queue_non_retryable_error_emits_error_once() -> None:
    collector = EventCollector()

    def missing(text, source, target, model, call_number):
        raise TranslationModelNotFoundError("model is not installed")

    translator = FakeTranslator(missing)
    queue = make_queue(collector, translator, max_retries=2)
    queue.start()
    try:
        queue.submit("u1", "hello", "zh")
        error = collector.wait_for(lambda item: item[0] == "translation.error")
    finally:
        assert queue.stop(1.0) is True
    assert translator.call_count == 1
    assert error[1] == {
        "sessionId": "s1",
        "utteranceId": "u1",
        "code": "translation_model_not_found",
        "message": "model is not installed",
        "retryable": False,
    }
    assert not any(name == "translation.final" for name, _ in collector.snapshot())


def test_queue_retryable_error_becomes_error_after_retries() -> None:
    collector = EventCollector()

    def timeout(text, source, target, model, call_number):
        raise TranslationTimeoutError("too slow")

    translator = FakeTranslator(timeout)
    queue = make_queue(collector, translator, max_retries=1, retry_delay_s=0.0)
    queue.start()
    try:
        queue.submit("u1", "hello", "zh")
        error = collector.wait_for(lambda item: item[0] == "translation.error")
    finally:
        assert queue.stop(1.0) is True
    assert translator.call_count == 2
    assert error[1]["code"] == "translation_timeout"
    assert error[1]["retryable"] is True
    assert error[1]["utteranceId"] == "u1"


def test_queue_missing_model_emits_one_session_level_error() -> None:
    collector = EventCollector()
    translator = FakeTranslator()
    queue = make_queue(collector, translator, model="")
    queue.start()
    try:
        error = collector.wait_for(lambda item: item[0] == "translation.error")
        queue.submit("u1", "hello", "zh")
    finally:
        assert queue.stop(1.0) is True
    assert error[1]["utteranceId"] is None
    assert error[1]["code"] == ERR_MODEL_REQUIRED
    assert error[1]["retryable"] is False
    assert translator.call_count == 0
    assert [name for name, _ in collector.snapshot()] == ["translation.error"]


def test_queue_auto_target_requires_explicit_target_for_other_languages() -> None:
    collector = EventCollector()
    translator = FakeTranslator()
    queue = make_queue(collector, translator, target_language="auto")
    queue.start()
    try:
        queue.submit("u1", "こんにちは", "ja")
        error = collector.wait_for(lambda item: item[0] == "translation.error")
    finally:
        assert queue.stop(1.0) is True
    assert error[1]["code"] == ERR_TARGET_REQUIRED
    assert error[1]["utteranceId"] == "u1"
    assert error[1]["retryable"] is False
    assert translator.call_count == 0

    explicit_collector = EventCollector()
    explicit_translator = FakeTranslator()
    explicit_queue = make_queue(
        explicit_collector, explicit_translator, target_language="en"
    )
    explicit_queue.start()
    try:
        explicit_queue.submit("u1", "こんにちは", "ja")
        final = explicit_collector.wait_for(lambda item: item[0] == "translation.final")
    finally:
        assert explicit_queue.stop(1.0) is True
    assert final[1]["text"] == "en:こんにちは"
    assert explicit_translator.calls[0]["target_language"] == "en"


def test_queue_stop_with_slow_translation_is_bounded_and_suppresses_late_events() -> None:
    collector = EventCollector()
    started = threading.Event()
    release = threading.Event()

    def slow(text, source, target, model, call_number):
        started.set()
        release.wait(timeout=3.0)
        return "late translation"

    translator = FakeTranslator(slow)
    queue = make_queue(collector, translator, shutdown_grace_s=0.05)
    queue.start()
    queue.submit("u1", "hello", "zh")
    assert started.wait(timeout=1.0)
    assert queue.stop(0.05) is False
    release.set()
    deadline = time.monotonic() + 2.0
    while queue.is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert queue.is_alive() is False
    time.sleep(0.05)
    assert collector.snapshot() == []


class _FakeOllamaServer:
    def __init__(self, responder: Callable[[str, bytes], tuple[int, bytes]]) -> None:
        self.responder = responder
        self.requests: list[tuple[str, str, bytes]] = []

        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

            def _handle(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or 0)
                body = self.rfile.read(length) if length else b""
                owner.requests.append((self.command, self.path, body))
                status, payload = owner.responder(self.path, body)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                    pass

            def do_GET(self) -> None:  # noqa: N802
                self._handle()

            def do_POST(self) -> None:  # noqa: N802
                self._handle()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self) -> "_FakeOllamaServer":
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)


def test_ollama_translator_lists_models_and_translates() -> None:
    def responder(path: str, body: bytes) -> tuple[int, bytes]:
        if path == "/api/tags":
            return 200, json.dumps(
                {
                    "models": [
                        {"name": "llama3.2:3b", "size": 1900000000, "modified_at": "2026-01-01T00:00:00Z"},
                        {"model": "gemma3:12b", "size": "bad"},
                        {"name": ""},
                    ]
                }
            ).encode("utf-8")
        if path == "/api/chat":
            return 200, json.dumps(
                {"message": {"role": "assistant", "content": '  "Hello everyone"  '}}
            ).encode("utf-8")
        return 404, b'{"error":"not found"}'

    with _FakeOllamaServer(responder) as server:
        translator = OllamaTranslator(url=server.url, timeout_s=2.0)
        models = translator.list_models()
        assert models == [
            {"name": "llama3.2:3b", "sizeBytes": 1900000000, "modifiedAt": "2026-01-01T00:00:00Z"},
            {"name": "gemma3:12b", "sizeBytes": None, "modifiedAt": None},
        ]
        translated = translator.translate(
            "大家好", source_language="zh", target_language="en", model="llama3.2:3b"
        )
        assert translated == "Hello everyone"
        chat_requests = [req for req in server.requests if req[1] == "/api/chat"]
        assert len(chat_requests) == 1
        payload = json.loads(chat_requests[0][2].decode("utf-8"))
        assert payload["model"] == "llama3.2:3b"
        assert payload["stream"] is False
        assert payload["options"] == {"temperature": 0}
        assert payload["messages"][1] == {"role": "user", "content": "大家好"}
        assert "English" in payload["messages"][0]["content"]


@pytest.mark.parametrize(
    ("status", "body", "expected_code", "retryable"),
    [
        (404, b'{"error":"model llama missing"}', "translation_model_not_found", False),
        (500, b'{"error":"internal"}', "translation_unavailable", True),
        (400, b'{"error":"bad request"}', "translation_failed", True),
    ],
)
def test_ollama_translator_maps_http_errors(status, body, expected_code, retryable) -> None:
    def responder(path: str, request_body: bytes) -> tuple[int, bytes]:
        return status, body

    with _FakeOllamaServer(responder) as server:
        translator = OllamaTranslator(url=server.url, timeout_s=2.0)
        with pytest.raises(Exception) as excinfo:
            translator.translate("hi", source_language="en", target_language="zh", model="m")
        error = excinfo.value
        assert isinstance(error, Exception)
        assert getattr(error, "code", None) == expected_code
        assert getattr(error, "retryable", None) is retryable


def test_ollama_translator_invalid_payloads() -> None:
    def responder(path: str, body: bytes) -> tuple[int, bytes]:
        if path == "/api/chat":
            return 200, b'{"message":{"content":"   "}}'
        return 200, b"not json"

    with _FakeOllamaServer(responder) as server:
        translator = OllamaTranslator(url=server.url, timeout_s=2.0)
        with pytest.raises(TranslationFailedError):
            translator.translate("hi", source_language="en", target_language="zh", model="m")
        with pytest.raises(TranslationFailedError):
            translator.list_models()


def test_ollama_translator_timeout_and_unreachable() -> None:
    def slow_responder(path: str, body: bytes) -> tuple[int, bytes]:
        time.sleep(0.4)
        return 200, json.dumps({"message": {"content": "too late"}}).encode("utf-8")

    with _FakeOllamaServer(slow_responder) as server:
        translator = OllamaTranslator(url=server.url, timeout_s=0.05)
        with pytest.raises(TranslationTimeoutError):
            translator.translate("hi", source_language="en", target_language="zh", model="m")

    unreachable = OllamaTranslator(url="http://127.0.0.1:1", timeout_s=0.3)
    with pytest.raises((TranslationUnavailableError, TranslationTimeoutError)):
        unreachable.list_models()
