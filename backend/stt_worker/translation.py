"""Realtime subtitle translation for the production sidecar.

Only stable final subtitles are translated. Translation runs on a dedicated
FIFO worker so slow or unavailable Ollama never blocks audio capture or ASR.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass
from queue import Empty, Queue
from typing import Any, Callable, Protocol

from .languages import (
    normalize_target_language,
    resolve_target_language,
)

logger = logging.getLogger("stt_worker.translation")

EventSink = Callable[[str, dict[str, Any]], None]

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_TIMEOUT_S = 90.0
DEFAULT_MAX_RETRIES = 1
DEFAULT_RETRY_DELAY_S = 0.25
DEFAULT_SHUTDOWN_GRACE_S = 2.0
DEFAULT_CACHE_SIZE = 256

TRANSLATION_ENGINES = ("ollama",)

ERR_MODEL_REQUIRED = "translation_model_required"
ERR_TARGET_REQUIRED = "translation_target_required"

TARGET_LANGUAGE_NAMES = {
    "zh": "Simplified Chinese",
    "en": "English",
    "ja": "Japanese",
    "ko": "Korean",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "ru": "Russian",
    "pt": "Portuguese",
    "it": "Italian",
    "ar": "Arabic",
    "hi": "Hindi",
}


class TranslationConfigError(ValueError):
    """Invalid translation configuration supplied by the client."""


class TranslationError(RuntimeError):
    code = "translation_failed"
    retryable = True

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        if retryable is not None:
            self.retryable = retryable


class TranslationUnavailableError(TranslationError):
    code = "translation_unavailable"
    retryable = True


class TranslationTimeoutError(TranslationError):
    code = "translation_timeout"
    retryable = True


class TranslationModelNotFoundError(TranslationError):
    code = "translation_model_not_found"
    retryable = False


class TranslationFailedError(TranslationError):
    code = "translation_failed"
    retryable = True


@dataclass(frozen=True, slots=True)
class TranslationConfig:
    enabled: bool = False
    engine: str = "ollama"
    model: str = ""
    target_language: str = "auto"
    url: str = DEFAULT_OLLAMA_URL


@dataclass(frozen=True, slots=True)
class TranslationJob:
    utterance_id: str
    text: str
    source_language: str
    enqueued_at: float


class Translator(Protocol):
    name: str

    def translate(
        self,
        text: str,
        *,
        source_language: str,
        target_language: str,
        model: str,
    ) -> str: ...


def normalize_ollama_url(raw: object) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise TranslationConfigError("translation url must be a non-empty string")
    url = raw.strip().rstrip("/")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise TranslationConfigError("translation url must be an http(s) URL")
    return url


def default_ollama_url() -> str:
    raw = os.environ.get("STT_OLLAMA_URL", "").strip()
    if not raw:
        return DEFAULT_OLLAMA_URL
    try:
        return normalize_ollama_url(raw)
    except TranslationConfigError:
        logger.warning("ignoring invalid STT_OLLAMA_URL; using default %s", DEFAULT_OLLAMA_URL)
        return DEFAULT_OLLAMA_URL


def parse_translation_config(raw: object) -> TranslationConfig | None:
    """Parse the optional ``session.start.params.translation`` object.

    ``None`` means translation is disabled. ``enabled: false`` is also disabled.
    Structural errors raise; Ollama reachability and model selection are checked
    later, at runtime, so they never prevent a session from starting.
    """

    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TranslationConfigError("translation must be an object")

    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise TranslationConfigError("translation.enabled must be a boolean")
    if not enabled:
        return None

    engine = raw.get("engine", "ollama")
    if not isinstance(engine, str) or engine not in TRANSLATION_ENGINES:
        raise TranslationConfigError(f"unsupported translation engine: {engine!r}")

    model = raw.get("model", "")
    if not isinstance(model, str):
        raise TranslationConfigError("translation.model must be a string")

    target = normalize_target_language(raw.get("targetLanguage"))

    url_raw = raw.get("url")
    url = normalize_ollama_url(url_raw) if url_raw is not None else default_ollama_url()

    return TranslationConfig(
        enabled=True,
        engine=engine,
        model=model.strip(),
        target_language=target,
        url=url,
    )


def clean_translation(text: str) -> str:
    """Normalize a model translation for display as one subtitle line."""

    cleaned = " ".join(text.split()).strip()
    pairs = [('"', '"'), ("'", "'"), ("`", "`"), ("“", "”"), ("「", "」"), ("『", "』")]
    for left, right in pairs:
        if len(cleaned) >= 2 and cleaned.startswith(left) and cleaned.endswith(right):
            cleaned = cleaned[len(left) : -len(right)].strip()
            break
    return cleaned


def _ollama_error_detail(body: bytes) -> str:
    try:
        payload = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return body.decode("utf-8", "replace").strip()[:240]
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, str):
            return error.strip()[:240]
    return ""


class OllamaTranslator:
    """Minimal Ollama client using only the Python standard library."""

    name = "ollama"

    def __init__(
        self,
        *,
        url: str = DEFAULT_OLLAMA_URL,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self.url = normalize_ollama_url(url)
        self.timeout_s = float(timeout_s)

    def _request_json(self, path: str, payload: dict[str, Any] | None = None) -> Any:
        body: bytes | None = None
        headers = {"Accept": "application/json"}
        method = "GET"
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
            method = "POST"
        request = urllib.request.Request(
            self.url + path, data=body, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            try:
                detail = _ollama_error_detail(exc.read())
            except Exception:  # noqa: BLE001
                detail = ""
            if exc.code == 404:
                raise TranslationModelNotFoundError(
                    detail or "Ollama model not found (HTTP 404)"
                ) from exc
            if exc.code >= 500:
                raise TranslationUnavailableError(
                    f"Ollama HTTP {exc.code}: {detail or 'server error'}"
                ) from exc
            raise TranslationFailedError(
                f"Ollama HTTP {exc.code}: {detail or 'request failed'}"
            ) from exc
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise TranslationTimeoutError(
                    f"Ollama request timed out after {self.timeout_s:g}s"
                ) from exc
            raise TranslationUnavailableError(
                f"cannot reach Ollama at {self.url}: {reason}"
            ) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise TranslationTimeoutError(
                f"Ollama request timed out after {self.timeout_s:g}s"
            ) from exc
        except OSError as exc:
            raise TranslationUnavailableError(
                f"cannot reach Ollama at {self.url}: {exc}"
            ) from exc

        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise TranslationFailedError("Ollama returned invalid JSON") from exc

    def list_models(self) -> list[dict[str, Any]]:
        data = self._request_json("/api/tags")
        raw_models = data.get("models", []) if isinstance(data, dict) else None
        if not isinstance(raw_models, list):
            raise TranslationFailedError("Ollama /api/tags returned an unexpected payload")
        models: list[dict[str, Any]] = []
        for raw in raw_models:
            if not isinstance(raw, dict):
                continue
            name = raw.get("name") or raw.get("model")
            if not isinstance(name, str) or not name.strip():
                continue
            size = raw.get("size")
            modified = raw.get("modified_at")
            models.append(
                {
                    "name": name.strip(),
                    "sizeBytes": size if isinstance(size, int) and not isinstance(size, bool) else None,
                    "modifiedAt": modified if isinstance(modified, str) else None,
                }
            )
        return models

    def translate(
        self,
        text: str,
        *,
        source_language: str,
        target_language: str,
        model: str,
    ) -> str:
        target_name = TARGET_LANGUAGE_NAMES.get(target_language, target_language)
        system_prompt = (
            "You are a professional subtitle translator. Translate the user's "
            f"subtitle text into {target_name}. Preserve the meaning, tone and "
            "proper nouns. Return only the translation, with no quotes, "
            "explanations, notes or original text."
        )
        payload = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
            "options": {"temperature": 0},
        }
        data = self._request_json("/api/chat", payload=payload)
        message = data.get("message") if isinstance(data, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise TranslationFailedError("Ollama response did not contain message.content")
        translated = clean_translation(content)
        if not translated:
            raise TranslationFailedError("Ollama returned an empty translation")
        return translated


class TranslationQueue:
    """FIFO translation worker scoped to one realtime session."""

    def __init__(
        self,
        *,
        session_id: str,
        config: TranslationConfig,
        emit_event: EventSink,
        translator: Translator | None = None,
        translator_factory: Callable[[TranslationConfig], Translator] | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_delay_s: float = DEFAULT_RETRY_DELAY_S,
        shutdown_grace_s: float = DEFAULT_SHUTDOWN_GRACE_S,
        cache_size: int = DEFAULT_CACHE_SIZE,
    ) -> None:
        self.session_id = session_id
        self.config = config
        self._emit_event = emit_event
        self._translator = translator or (
            translator_factory(config) if translator_factory else OllamaTranslator(url=config.url)
        )
        self._max_retries = max(0, int(max_retries))
        self._retry_delay_s = max(0.0, float(retry_delay_s))
        self._shutdown_grace_s = max(0.0, float(shutdown_grace_s))
        self._cache_size = max(0, int(cache_size))
        self._cache: OrderedDict[tuple[str, str, str, str, str], str] = OrderedDict()
        self._queue: Queue[TranslationJob | object] = Queue()
        self._sentinel = object()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._emit_lock = threading.Lock()
        self._suppress_events = False

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run,
            name=f"stt-translation-{self.session_id}",
            daemon=True,
        )
        self._thread.start()

    def submit(self, utterance_id: str, text: str, source_language: str) -> None:
        if self._stop.is_set() or not self.config.enabled or not self.config.model:
            return
        text = " ".join(text.split()).strip()
        if not text:
            return
        self._queue.put(
            TranslationJob(
                utterance_id=utterance_id,
                text=text,
                source_language=(source_language or "auto").strip().lower(),
                enqueued_at=time.monotonic(),
            )
        )

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def stop(self, grace_s: float | None = None) -> bool:
        self._stop.set()
        self._queue.put(self._sentinel)
        thread = self._thread
        if thread is None:
            return True
        timeout = self._shutdown_grace_s if grace_s is None else max(0.0, float(grace_s))
        thread.join(timeout)
        alive = thread.is_alive()
        if alive:
            with self._emit_lock:
                self._suppress_events = True
        return not alive

    def _emit(self, name: str, data: dict[str, Any]) -> None:
        with self._emit_lock:
            if self._suppress_events:
                return
            self._emit_event(name, data)

    def _emit_final(
        self,
        job: TranslationJob,
        translated: str,
        source: str,
        target: str,
        *,
        cached: bool,
        started_at: float,
        queue_wait_ms: int,
    ) -> None:
        now = time.monotonic()
        self._emit(
            "translation.final",
            {
                "sessionId": self.session_id,
                "utteranceId": job.utterance_id,
                "sourceLanguage": source,
                "targetLanguage": target,
                "text": translated,
                "engine": self.config.engine,
                "model": self.config.model,
                "cached": cached,
                "latencyMs": max(0, int((now - job.enqueued_at) * 1000)),
                "queueWaitMs": queue_wait_ms,
                "serviceMs": max(0, int((now - started_at) * 1000)),
            },
        )

    def _emit_error(
        self,
        utterance_id: str | None,
        code: str,
        message: str,
        retryable: bool,
    ) -> None:
        self._emit(
            "translation.error",
            {
                "sessionId": self.session_id,
                "utteranceId": utterance_id,
                "code": code,
                "message": message,
                "retryable": bool(retryable),
            },
        )

    def _remember(self, key: tuple[str, str, str, str, str], text: str) -> None:
        if self._cache_size <= 0:
            return
        self._cache[key] = text
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)

    def _run(self) -> None:
        if not self.config.model:
            self._emit_error(
                None,
                ERR_MODEL_REQUIRED,
                "no translation model selected",
                retryable=False,
            )
            return

        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.1)
            except Empty:
                continue
            if item is self._sentinel or self._stop.is_set():
                break
            assert isinstance(item, TranslationJob)
            self._process(item)

    def _process(self, job: TranslationJob) -> None:
        started_at = time.monotonic()
        queue_wait_ms = max(0, int((started_at - job.enqueued_at) * 1000))
        source = job.source_language or "auto"
        target = resolve_target_language(source, self.config.target_language)
        if target is None:
            self._emit_error(
                job.utterance_id,
                ERR_TARGET_REQUIRED,
                f"automatic target language supports zh<->en only; select an explicit target (source: {source})",
                retryable=False,
            )
            return
        if target == source:
            return

        cache_key = (
            self.config.engine,
            self.config.model,
            source,
            target,
            job.text,
        )
        cached = self._cache.get(cache_key)
        if cached is not None:
            self._cache.move_to_end(cache_key)
            self._emit_final(
                job,
                cached,
                source,
                target,
                cached=True,
                started_at=started_at,
                queue_wait_ms=queue_wait_ms,
            )
            return

        last_error: TranslationError | None = None
        for attempt in range(self._max_retries + 1):
            if attempt > 0 and self._stop.is_set():
                break
            try:
                translated = self._translator.translate(
                    job.text,
                    source_language=source,
                    target_language=target,
                    model=self.config.model,
                )
                translated = clean_translation(translated)
                if not translated:
                    raise TranslationFailedError("translator returned an empty result")
            except TranslationError as exc:
                last_error = exc
                if not exc.retryable or attempt >= self._max_retries:
                    break
                if self._retry_delay_s > 0 and self._stop.wait(self._retry_delay_s):
                    break
                continue
            except Exception as exc:  # noqa: BLE001
                last_error = TranslationFailedError(
                    f"unexpected translator error: {type(exc).__name__}: {exc}",
                    retryable=False,
                )
                break

            self._remember(cache_key, translated)
            self._emit_final(
                job,
                translated,
                source,
                target,
                cached=False,
                started_at=started_at,
                queue_wait_ms=queue_wait_ms,
            )
            return

        if last_error is not None and not self._stop.is_set():
            self._emit_error(
                job.utterance_id,
                last_error.code,
                str(last_error),
                retryable=last_error.retryable,
            )
