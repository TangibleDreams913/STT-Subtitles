from __future__ import annotations

import pytest

from stt_worker.audio import DeviceUnavailableError, LoopbackDevice
from stt_worker.protocol import ErrorCode, Request, WorkerError
from stt_worker.session import SessionBusyError, SessionStopTimeoutError
from stt_worker.translation import TranslationConfig, TranslationUnavailableError
from stt_worker.worker import Worker

PHONE = LoopbackDevice(
    index=39, name="扬声器 (2- Realtek(R) Audio)", sample_rate=48000, channels=2, is_default=True
)
OTHER = LoopbackDevice(
    index=38, name="扬声器 (EDIFIER M25)", sample_rate=48000, channels=2, is_default=False
)


class FakeSession:
    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self.started = False

    def start(self) -> None:
        self.started = True


class FakeManager:
    def __init__(self, *, busy: bool = False, stop_result: bool = True, stop_error=None):
        self.busy = busy
        self.stop_result = stop_result
        self.stop_error = stop_error
        self.created = []
        self.stop_calls = []
        self.translations = []

    def create_session(self, device, language, *, translation=None):
        if self.busy:
            raise SessionBusyError("already running")
        session = FakeSession(f"s{len(self.created) + 1}")
        self.created.append((device, language, session))
        self.translations.append(translation)
        return session

    def stop(self, timeout=5.0):
        self.stop_calls.append(timeout)
        if self.stop_error is not None:
            raise self.stop_error
        return self.stop_result


class FakeSelector:
    def __init__(self) -> None:
        self.calls = []

    def __call__(self, *, index=None, name=None):
        self.calls.append((index, name))
        if index in (None, 39) and name in (None, PHONE.name):
            return PHONE
        if index is None and name == OTHER.name:
            return OTHER
        raise DeviceUnavailableError("loopback device not found")


def make_worker(manager=None, selector=None, *, model_lister=None, translator_factory=None):
    events = []
    worker = Worker(
        session_manager=manager or FakeManager(),
        device_lister=lambda: [PHONE, OTHER],
        device_selector=selector or FakeSelector(),
        translation_model_lister=model_lister,
        translator_factory=translator_factory,
    )
    worker.set_event_sink(lambda name, data: events.append((name, data)))
    return worker, events


def request(worker, method, params=None, request_id="r1"):
    return worker.dispatch(Request(id=request_id, method=method, params=params or {}))


def test_audio_list_devices_and_capabilities() -> None:
    worker, _events = make_worker()
    result = request(worker, "audio.listDevices")
    assert result["defaultIndex"] == 39
    assert [device["index"] for device in result["devices"]] == [39, 38]
    assert result["devices"][0]["name"] == PHONE.name
    caps = request(worker, "capabilities")
    asr = caps["engines"]["asr"]
    assert asr["status"] == "available"
    assert asr["model"] == "large-v3-turbo"
    assert {item["code"] for item in asr["languages"]} >= {"auto", "zh", "en", "ja", "ko"}
    translation = caps["engines"]["translation"]
    assert translation["status"] == "available"
    assert translation["defaultEngine"] == "ollama"
    assert translation["defaultTargetLanguage"] == "auto"
    assert translation["defaultUrl"].startswith("http://")
    assert {item["code"] for item in translation["targetLanguages"]} >= {
        "auto",
        "zh",
        "en",
        "ja",
        "ko",
    }
    assert {item["id"]: item["status"] for item in translation["engines"]} == {
        "ollama": "available",
        "local": "planned",
    }


def test_session_start_response_then_deferred_thread_start() -> None:
    manager = FakeManager()
    selector = FakeSelector()
    worker, _events = make_worker(manager, selector)
    result = request(worker, "session.start", {"deviceIndex": 39, "deviceName": PHONE.name, "language": "zh"}, "s1")
    assert result == {"accepted": True, "sessionId": "s1", "state": "starting"}
    device, language, session = manager.created[0]
    assert device.index == 39 and language == "zh"
    assert selector.calls[-1] == (39, PHONE.name)
    assert session.started is False  # the runner starts it only after the response is written
    callback = worker.take_after_response()
    assert callback is not None
    callback()
    assert session.started is True
    assert worker.take_after_response() is None


def test_session_start_defaults_to_auto_and_default_device() -> None:
    manager = FakeManager()
    selector = FakeSelector()
    worker, _ = make_worker(manager, selector)
    result = request(worker, "session.start", {})
    assert result["sessionId"] == "s1"
    device, language, _session = manager.created[0]
    assert device.index == 39
    assert language == "auto"
    assert selector.calls[-1] == (None, None)


def test_session_start_validation_errors() -> None:
    worker, _ = make_worker()
    with pytest.raises(WorkerError) as exc:
        request(worker, "session.start", {"language": "xx"})
    assert exc.value.code == ErrorCode.UNSUPPORTED_LANGUAGE
    with pytest.raises(WorkerError) as exc:
        request(worker, "session.start", {"language": "zh", "deviceIndex": "39"})
    assert exc.value.code == ErrorCode.INVALID_PARAMS
    with pytest.raises(WorkerError) as exc:
        request(worker, "session.start", {"language": "zh", "deviceIndex": True})
    assert exc.value.code == ErrorCode.INVALID_PARAMS
    with pytest.raises(WorkerError) as exc:
        request(worker, "session.start", {"language": "zh", "deviceIndex": 12345})
    assert exc.value.code == ErrorCode.AUDIO_DEVICE_UNAVAILABLE
    with pytest.raises(WorkerError) as exc:
        request(worker, "session.start", {"language": "zh", "deviceName": 5})
    assert exc.value.code == ErrorCode.INVALID_PARAMS


def test_session_busy_error() -> None:
    worker, _ = make_worker(FakeManager(busy=True))
    with pytest.raises(WorkerError) as exc:
        request(worker, "session.start", {"language": "auto"})
    assert exc.value.code == ErrorCode.SESSION_BUSY
    assert worker.take_after_response() is None


def test_session_stop_and_timeout_mapping() -> None:
    worker, _ = make_worker(FakeManager(stop_result=True))
    assert request(worker, "session.stop") == {"stopped": True, "wasRunning": True}
    worker, _ = make_worker(FakeManager(stop_result=False))
    assert request(worker, "session.stop") == {"stopped": True, "wasRunning": False}
    worker, _ = make_worker(FakeManager(stop_error=SessionStopTimeoutError("slow")))
    with pytest.raises(WorkerError) as exc:
        request(worker, "session.stop")
    assert exc.value.code == ErrorCode.SESSION_STOP_TIMEOUT


def test_shutdown_stops_active_session_then_requests_exit() -> None:
    manager = FakeManager(stop_result=True)
    worker, _ = make_worker(manager)
    result = request(worker, "shutdown")
    assert result == {"stopping": True}
    assert worker.stop_requested is True
    assert len(manager.stop_calls) == 1


def test_translation_list_models_available_unavailable_and_validation() -> None:
    calls = []

    def lister(url: str):
        calls.append(url)
        return [{"name": "llama3.2:3b", "sizeBytes": 123, "modifiedAt": "2026-01-01"}]

    worker, _ = make_worker(model_lister=lister)
    result = request(worker, "translation.listModels")
    assert result["available"] is True
    assert result["models"] == [
        {"name": "llama3.2:3b", "sizeBytes": 123, "modifiedAt": "2026-01-01"}
    ]
    assert result["url"].startswith("http://")
    assert calls == [result["url"]]

    result = request(worker, "translation.listModels", {"url": "http://127.0.0.1:9999/"})
    assert result["url"] == "http://127.0.0.1:9999"
    assert calls[-1] == "http://127.0.0.1:9999"

    def unavailable(url: str):
        raise TranslationUnavailableError("ollama is down")

    worker_down, _ = make_worker(model_lister=unavailable)
    result = request(worker_down, "translation.listModels")
    assert result["available"] is False
    assert result["models"] == []
    assert result["error"] == {
        "code": "translation_unavailable",
        "message": "ollama is down",
    }

    worker_bad, _ = make_worker()
    with pytest.raises(WorkerError) as exc:
        request(worker_bad, "translation.listModels", {"url": "ftp://127.0.0.1:11434"})
    assert exc.value.code == ErrorCode.INVALID_PARAMS
    with pytest.raises(WorkerError) as exc:
        request(worker_bad, "translation.listModels", {"url": 42})
    assert exc.value.code == ErrorCode.INVALID_PARAMS


def test_session_start_passes_translation_config() -> None:
    manager = FakeManager()
    worker, _ = make_worker(manager)
    result = request(
        worker,
        "session.start",
        {
            "language": "auto",
            "translation": {
                "enabled": True,
                "engine": "ollama",
                "model": " llama3.2:3b ",
                "targetLanguage": "JA",
                "url": "http://127.0.0.1:9999/",
            },
        },
    )
    assert result == {"accepted": True, "sessionId": "s1", "state": "starting"}
    config = manager.translations[0]
    assert isinstance(config, TranslationConfig)
    assert config.enabled is True
    assert config.engine == "ollama"
    assert config.model == "llama3.2:3b"
    assert config.target_language == "ja"
    assert config.url == "http://127.0.0.1:9999"

    disabled_manager = FakeManager()
    worker, _ = make_worker(disabled_manager)
    request(worker, "session.start", {"translation": {"enabled": False, "model": "m"}})
    assert disabled_manager.translations[0] is None


def test_session_start_translation_validation_errors() -> None:
    manager = FakeManager()
    worker, _ = make_worker(manager)
    with pytest.raises(WorkerError) as exc:
        request(worker, "session.start", {"translation": {"targetLanguage": "xx"}})
    assert exc.value.code == ErrorCode.UNSUPPORTED_LANGUAGE
    for bad in (
        "not-an-object",
        {"enabled": "yes"},
        {"engine": "local"},
        {"model": 5},
        {"url": "ftp://127.0.0.1"},
    ):
        with pytest.raises(WorkerError) as exc:
            request(worker, "session.start", {"translation": bad})
        assert exc.value.code == ErrorCode.INVALID_PARAMS
    assert manager.created == []
