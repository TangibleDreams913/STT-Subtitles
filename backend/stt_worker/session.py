"""Realtime session lifecycle for the production sidecar.

One session at a time. A session runs on a dedicated thread that owns its
audio capture; the worker main loop stays responsive to requests. Events are
emitted through the worker's thread-safe sink.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from .asr_whisper import ModelUnavailableError
from .audio import (
    AudioError,
    CaptureError,
    DeviceUnavailableError,
    LoopbackCapture,
    LoopbackDevice,
)
from .translation import (
    DEFAULT_SHUTDOWN_GRACE_S,
    OllamaTranslator,
    TranslationConfig,
    TranslationQueue,
    Translator,
)

logger = logging.getLogger("stt_worker.session")

EventSink = Callable[[str, dict[str, Any]], None]
EngineFactory = Callable[[str], Any]
AudioFactory = Callable[[LoopbackDevice], Any]
TranslatorFactory = Callable[[TranslationConfig], Translator]


class SessionBusyError(RuntimeError):
    pass


class SessionStopTimeoutError(RuntimeError):
    pass


class RealtimeSession:
    def __init__(
        self,
        session_id: str,
        device: LoopbackDevice,
        language: str,
        *,
        engine_factory: EngineFactory,
        audio_factory: AudioFactory,
        emit_event: EventSink,
        translation: TranslationConfig | None = None,
        translator_factory: TranslatorFactory | None = None,
        translation_shutdown_grace_s: float = DEFAULT_SHUTDOWN_GRACE_S,
    ) -> None:
        self.session_id = session_id
        self.device = device
        self.language = language
        self._engine_factory = engine_factory
        self._audio_factory = audio_factory
        self._emit_event = emit_event
        self.translation_config = translation
        self._translator_factory = translator_factory
        self._translation_shutdown_grace_s = translation_shutdown_grace_s
        self._translation_queue: TranslationQueue | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.started = False

    def start(self) -> None:
        if self.started:
            return
        self.started = True
        self._thread = threading.Thread(
            target=self._run, name=f"stt-session-{self.session_id}", daemon=True
        )
        self._thread.start()

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def request_stop(self) -> None:
        self._stop_event.set()

    def join(self, timeout: float | None = None) -> bool:
        if self._thread is not None:
            self._thread.join(timeout)
        return not self.is_alive()

    def _state(
        self,
        state: str,
        *,
        detail: str | None = None,
        error: dict[str, str] | None = None,
        **extra: Any,
    ) -> None:
        data: dict[str, Any] = {"sessionId": self.session_id, "state": state}
        if detail:
            data["detail"] = detail
        if error is not None:
            data["error"] = error
        data.update(extra)
        self._emit_event("session.state", data)

    def _emit_subtitle(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "partial":
            self._emit_event(
                "subtitle.partial",
                {
                    "sessionId": self.session_id,
                    "utteranceId": event["utteranceId"],
                    "revision": int(event.get("revision", 1)),
                    "text": event["text"],
                },
            )
        elif kind == "final":
            data: dict[str, Any] = {
                "sessionId": self.session_id,
                "utteranceId": event["utteranceId"],
                "text": event["text"],
            }
            language = event.get("language")
            if isinstance(language, str) and language.strip():
                data["language"] = language.strip().lower()
            self._emit_event(
                "subtitle.final",
                data,
            )
            queue = self._translation_queue
            if queue is not None:
                queue.submit(
                    data["utteranceId"],
                    data["text"],
                    data.get("language") or self.language,
                )

    def _start_translation_queue(self) -> TranslationQueue | None:
        config = self.translation_config
        if config is None or not config.enabled:
            return None
        try:
            translator = (
                self._translator_factory(config)
                if self._translator_factory is not None
                else OllamaTranslator(url=config.url)
            )
            queue = TranslationQueue(
                session_id=self.session_id,
                config=config,
                translator=translator,
                emit_event=self._emit_event,
                shutdown_grace_s=self._translation_shutdown_grace_s,
            )
            queue.start()
            self._translation_queue = queue
            return queue
        except Exception as exc:  # noqa: BLE001
            logger.exception("session %s failed to start translation", self.session_id)
            self._emit_event(
                "translation.error",
                {
                    "sessionId": self.session_id,
                    "utteranceId": None,
                    "code": "translation_failed",
                    "message": f"failed to start translation: {type(exc).__name__}: {exc}",
                    "retryable": False,
                },
            )
            return None

    def _finish_translation(self) -> None:
        queue = self._translation_queue
        self._translation_queue = None
        if queue is None:
            return
        try:
            queue.stop(self._translation_shutdown_grace_s)
        except Exception:  # noqa: BLE001
            logger.exception("session %s failed to stop translation cleanly", self.session_id)

    def _run(self) -> None:
        error: tuple[str, str] | None = None
        try:
            self._state("starting", detail="loading model and audio")
            engine = self._engine_factory(self.language)
            if not self._stop_event.is_set():
                with self._audio_factory(self.device) as audio:
                    if not self._stop_event.is_set():
                        self._state(
                            "listening",
                            device=self.device.name,
                            language=self.language,
                            asrDevice=getattr(engine, "device", None),
                        )
                        self._start_translation_queue()
                        while not self._stop_event.is_set():
                            chunk = audio.read_chunk()
                            if chunk is None:
                                # The endpoint is silent; loop back and re-check stop.
                                continue
                            if self._stop_event.is_set():
                                break
                            for event in engine.feed(chunk):
                                self._emit_subtitle(event)
                        # Graceful stop: flush active utterances before reporting stopped.
                        try:
                            for event in engine.finish():
                                self._emit_subtitle(event)
                        except Exception:  # noqa: BLE001
                            logger.exception("failed to flush final subtitles on stop")
        except ModelUnavailableError as exc:
            logger.error("session %s model unavailable: %s", self.session_id, exc)
            error = ("model_unavailable", str(exc))
        except DeviceUnavailableError as exc:
            logger.error("session %s audio device unavailable: %s", self.session_id, exc)
            error = ("audio_device_unavailable", str(exc))
        except CaptureError as exc:
            logger.error("session %s capture failed: %s", self.session_id, exc)
            error = ("audio_capture_failed", str(exc))
        except Exception as exc:  # noqa: BLE001
            logger.exception("session %s failed unexpectedly", self.session_id)
            error = ("internal_error", f"{type(exc).__name__}: {exc}")
        finally:
            self._finish_translation()

        if error is not None:
            self._state(
                "error",
                error={"code": error[0], "message": error[1]},
            )
        else:
            self._state("stopped")


class SessionManager:
    """Creates, owns and stops the single active realtime session."""

    def __init__(
        self,
        *,
        emit_event: EventSink,
        engine_factory: EngineFactory,
        audio_factory: AudioFactory = LoopbackCapture,
        translator_factory: TranslatorFactory | None = None,
        translation_shutdown_grace_s: float = DEFAULT_SHUTDOWN_GRACE_S,
    ) -> None:
        self._emit_event = emit_event
        self._engine_factory = engine_factory
        self._audio_factory = audio_factory
        self._translator_factory = translator_factory
        self._translation_shutdown_grace_s = translation_shutdown_grace_s
        self._lock = threading.RLock()
        self._active: RealtimeSession | None = None
        self._next_id = 1

    @property
    def active(self) -> RealtimeSession | None:
        with self._lock:
            return self._active

    def create_session(
        self,
        device: LoopbackDevice,
        language: str,
        *,
        translation: TranslationConfig | None = None,
    ) -> RealtimeSession:
        """Create (but do not start) a session; rejects while another is alive."""

        with self._lock:
            if self._active is not None and self._active.is_alive():
                raise SessionBusyError(
                    f"a realtime session is already running ({self._active.session_id})"
                )
            self._active = None
            session_id = f"s{self._next_id}"
            self._next_id += 1
            session = RealtimeSession(
                session_id,
                device,
                language,
                engine_factory=self._engine_factory,
                audio_factory=self._audio_factory,
                emit_event=self._emit_event,
                translation=translation,
                translator_factory=self._translator_factory,
                translation_shutdown_grace_s=self._translation_shutdown_grace_s,
            )
            self._active = session
            return session

    def stop(self, timeout: float = 5.0) -> bool:
        """Stop the active session and wait for its thread. Returns wasRunning."""

        with self._lock:
            session = self._active
        if session is None:
            return False
        was_running = bool(session.started and session.is_alive())
        session.request_stop()
        joined = session.join(timeout)
        if not joined:
            raise SessionStopTimeoutError(
                f"session {session.session_id} did not stop within {timeout:.1f}s"
            )
        with self._lock:
            if self._active is session:
                self._active = None
        return was_running
