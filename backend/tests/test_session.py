from __future__ import annotations

import threading
import time

import numpy as np
import pytest

from stt_worker.asr_whisper import ModelUnavailableError
from stt_worker.audio import DeviceUnavailableError, LoopbackDevice
from stt_worker.session import (
    SessionBusyError,
    SessionManager,
    SessionStopTimeoutError,
)

DEVICE = LoopbackDevice(
    index=1, name="Fake Loopback (test only)", sample_rate=16000, channels=1, is_default=True
)


class EventCollector:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self.events: list[tuple[str, dict]] = []

    def emit(self, name: str, data: dict) -> None:
        with self._cond:
            self.events.append((name, dict(data)))
            self._cond.notify_all()

    def snapshot(self) -> list[tuple[str, dict]]:
        with self._cond:
            return list(self.events)

    def wait_for(self, predicate, timeout: float = 3.0):
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                for event in self.events:
                    if predicate(event):
                        return event
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AssertionError(f"timed out waiting for event; got {self.events!r}")
                self._cond.wait(remaining)


class FakeEngine:
    def __init__(self, feed_script=None, finish_events=None) -> None:
        self.script = [list(item) for item in (feed_script or [])]
        self.finish_events = list(finish_events or [])
        self.device = "fake"
        self.feed_calls = 0

    def feed(self, chunk):
        self.feed_calls += 1
        return self.script.pop(0) if self.script else []

    def finish(self):
        return list(self.finish_events)


class FakeAudio:
    def __init__(self, chunk_sleep: float = 0.005, open_error: Exception | None = None) -> None:
        self.chunk_sleep = chunk_sleep
        self.open_error = open_error
        self.closed = False

    def __enter__(self):
        if self.open_error is not None:
            raise self.open_error
        return self

    def read_chunk(self):
        time.sleep(self.chunk_sleep)
        return np.zeros(1600, dtype=np.float32)

    def __exit__(self, exc_type, exc, tb):
        self.closed = True


def make_manager(collector: EventCollector, engine_factory, audio_factory=None) -> SessionManager:
    return SessionManager(
        emit_event=collector.emit,
        engine_factory=engine_factory,
        audio_factory=audio_factory or (lambda device: FakeAudio()),
    )


def test_session_partial_final_and_stop_lifecycle() -> None:
    collector = EventCollector()
    audio_instances: list[FakeAudio] = []

    def audio_factory(device):
        audio = FakeAudio()
        audio_instances.append(audio)
        return audio

    script = [
        [{"type": "partial", "utteranceId": "u1", "revision": 1, "text": "你好"}],
        [{"type": "partial", "utteranceId": "u1", "revision": 2, "text": "你好世界"}],
        [{"type": "final", "utteranceId": "u1", "text": "你好世界。"}],
    ]
    manager = make_manager(collector, lambda language: FakeEngine(script), audio_factory)
    session = manager.create_session(DEVICE, "zh")
    assert session.session_id == "s1"
    assert session.started is False
    session.start()
    assert session.is_alive() is True

    collector.wait_for(
        lambda item: item[0] == "subtitle.final" and item[1]["utteranceId"] == "u1"
    )
    names = [name for name, _ in collector.snapshot()]
    assert names[0] == "session.state" and collector.snapshot()[0][1]["state"] == "starting"
    assert ("session.state", {"sessionId": "s1", "state": "listening", "device": DEVICE.name, "language": "zh", "asrDevice": "fake"}) in collector.snapshot()
    partials = [data for name, data in collector.snapshot() if name == "subtitle.partial"]
    assert [p["revision"] for p in partials] == [1, 2]
    assert [p["utteranceId"] for p in partials] == ["u1", "u1"]
    assert all(p["sessionId"] == "s1" for p in partials)
    final = next(data for name, data in collector.snapshot() if name == "subtitle.final")
    assert final == {"sessionId": "s1", "utteranceId": "u1", "text": "你好世界。"}

    was_running = manager.stop(timeout=3.0)
    assert was_running is True
    assert manager.active is None
    assert session.is_alive() is False
    assert audio_instances[0].closed is True
    stopped = collector.wait_for(lambda item: item[0] == "session.state" and item[1]["state"] == "stopped")
    events = collector.snapshot()
    assert events.index(stopped) > max(i for i, item in enumerate(events) if item[0] == "subtitle.final")


def test_graceful_stop_flushes_final_before_stopped() -> None:
    collector = EventCollector()
    engine = FakeEngine([], finish_events=[{"type": "final", "utteranceId": "u9", "text": "收尾字幕"}])
    manager = make_manager(collector, lambda language: engine)
    session = manager.create_session(DEVICE, "en")
    session.start()
    collector.wait_for(lambda item: item[0] == "session.state" and item[1]["state"] == "listening")
    assert manager.stop(timeout=3.0) is True
    collector.wait_for(lambda item: item[0] == "session.state" and item[1]["state"] == "stopped")
    events = collector.snapshot()
    final_index = next(i for i, item in enumerate(events) if item[0] == "subtitle.final")
    stopped_index = next(i for i, item in enumerate(events) if item[0] == "session.state" and item[1]["state"] == "stopped")
    assert final_index < stopped_index
    assert events[final_index][1] == {"sessionId": "s1", "utteranceId": "u9", "text": "收尾字幕"}


def test_session_busy_and_restart_gets_new_id() -> None:
    collector = EventCollector()
    manager = make_manager(collector, lambda language: FakeEngine())
    first = manager.create_session(DEVICE, "zh")
    first.start()
    collector.wait_for(lambda item: item[1].get("state") == "listening")
    with pytest.raises(SessionBusyError):
        manager.create_session(DEVICE, "zh")
    assert manager.stop(timeout=3.0) is True

    second = manager.create_session(DEVICE, "en")
    assert second.session_id == "s2"
    second.start()
    collector.wait_for(lambda item: item[0] == "session.state" and item[1].get("sessionId") == "s2" and item[1]["state"] == "listening")
    assert manager.stop(timeout=3.0) is True


def test_model_unavailable_is_reported_as_error_state() -> None:
    collector = EventCollector()

    def failing_factory(language):
        raise ModelUnavailableError("model files missing")

    manager = make_manager(collector, failing_factory)
    session = manager.create_session(DEVICE, "zh")
    session.start()
    error = collector.wait_for(lambda item: item[0] == "session.state" and item[1]["state"] == "error")
    assert error[1]["sessionId"] == "s1"
    assert error[1]["error"]["code"] == "model_unavailable"
    assert "model files missing" in error[1]["error"]["message"]
    assert session.join(timeout=2.0) is True
    # A finished/error session must not block the next session.
    next_session = manager.create_session(DEVICE, "zh")
    assert next_session.session_id == "s2"


def test_audio_open_error_is_reported_as_device_error() -> None:
    collector = EventCollector()
    manager = make_manager(
        collector,
        lambda language: FakeEngine(),
        lambda device: FakeAudio(open_error=DeviceUnavailableError("device vanished")),
    )
    session = manager.create_session(DEVICE, "zh")
    session.start()
    error = collector.wait_for(lambda item: item[0] == "session.state" and item[1]["state"] == "error")
    assert error[1]["error"]["code"] == "audio_device_unavailable"
    assert "device vanished" in error[1]["error"]["message"]
    assert session.join(timeout=2.0) is True


def test_stop_timeout_then_cleanup() -> None:
    collector = EventCollector()
    manager = make_manager(
        collector,
        lambda language: FakeEngine(),
        lambda device: FakeAudio(chunk_sleep=0.35),
    )
    session = manager.create_session(DEVICE, "zh")
    session.start()
    collector.wait_for(lambda item: item[1].get("state") == "listening")
    with pytest.raises(SessionStopTimeoutError):
        manager.stop(timeout=0.05)
    assert session.is_alive() is True
    # Let the blocking read return; a second stop must join and clear the slot.
    collector.wait_for(lambda item: item[1].get("state") == "stopped", timeout=3.0)
    manager.stop(timeout=2.0)
    assert manager.active is None
    assert session.is_alive() is False
