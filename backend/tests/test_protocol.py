"""Integration tests: spawn the real sidecar and speak JSON-lines over pipes."""

from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from stt_worker.protocol import PROTOCOL_VERSION, encode

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class WorkerProcess:
    """Small test harness for a real ``python -m stt_worker`` process."""

    def __init__(self) -> None:
        self._proc = subprocess.Popen(
            [sys.executable, "-m", "stt_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=PROJECT_ROOT,
        )
        assert self._proc.stdin and self._proc.stdout and self._proc.stderr
        self._stdout: queue.Queue[bytes | None] = queue.Queue()
        self._stderr: queue.Queue[str | None] = queue.Queue()
        self._threads = [
            threading.Thread(target=self._pump_bytes, args=(self._proc.stdout, self._stdout), daemon=True),
            threading.Thread(target=self._pump_text, args=(self._proc.stderr, self._stderr), daemon=True),
        ]
        for thread in self._threads:
            thread.start()
        self.ready = self.next_frame()

    @staticmethod
    def _pump_bytes(stream, sink: queue.Queue) -> None:
        try:
            for line in iter(stream.readline, b""):
                sink.put(line)
        finally:
            sink.put(None)

    @staticmethod
    def _pump_text(stream, sink: queue.Queue) -> None:
        try:
            for line in iter(stream.readline, b""):
                sink.put(line.decode("utf-8", errors="replace"))
        finally:
            sink.put(None)

    def send_raw(self, data: bytes) -> None:
        assert self._proc.stdin is not None
        self._proc.stdin.write(data)
        self._proc.stdin.flush()

    def request(self, method: str, params: dict[str, Any] | None = None, *, request_id: str = "req-1") -> None:
        self.send_raw(encode({"id": request_id, "method": method, "params": params or {}}))

    def next_frame(self, timeout: float = 10.0) -> dict[str, Any]:
        try:
            line = self._stdout.get(timeout=timeout)
        except queue.Empty:
            pytest.fail(f"timed out waiting for a worker frame; stderr={self.stderr_so_far()!r}")
        assert line is not None, "worker closed stdout unexpectedly"
        return json.loads(line.decode("utf-8"))

    def next_response(self, request_id: str, timeout: float = 10.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            remaining = max(0.0, deadline - time.monotonic())
            frame = self.next_frame(timeout=remaining or 0.1)
            if frame.get("id") == request_id and "ok" in frame:
                return frame

    def stderr_so_far(self) -> str:
        lines: list[str] = []
        while True:
            try:
                line = self._stderr.get_nowait()
            except queue.Empty:
                break
            if line is not None:
                lines.append(line)
        return "".join(lines)

    def wait_for_stderr(self, needle: str, timeout: float = 5.0) -> str:
        deadline = time.monotonic() + timeout
        collected = ""
        while time.monotonic() < deadline:
            collected += self.stderr_so_far()
            if needle in collected:
                return collected
            time.sleep(0.02)
        pytest.fail(f"stderr never contained {needle!r}; stderr={collected!r}")

    def wait_exit(self, timeout: float = 10.0) -> int:
        try:
            return self._proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            pytest.fail("worker did not exit in time")

    def close(self) -> None:
        if self._proc.poll() is None:
            self._proc.kill()
            self._proc.wait(timeout=5)
        for stream in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
            if stream:
                stream.close()


@pytest.fixture
def worker():
    process = WorkerProcess()
    try:
        yield process
    finally:
        process.close()


def test_ready_handshake(worker: WorkerProcess) -> None:
    ready = worker.ready
    assert ready["event"] == "ready"
    data = ready["data"]
    assert data["protocol"] == PROTOCOL_VERSION
    assert data["workerVersion"] == "0.1.0"
    assert isinstance(data["pid"], int) and data["pid"] > 0
    assert data["pythonVersion"].startswith("3.12")


def test_ping(worker: WorkerProcess) -> None:
    worker.request("ping", request_id="ping-1")
    response = worker.next_response("ping-1")
    assert response["ok"] is True
    assert response["result"] == {
        "pong": True,
        "protocol": PROTOCOL_VERSION,
        "workerVersion": "0.1.0",
    }


def test_capabilities_shape_and_utf8(worker: WorkerProcess) -> None:
    worker.request("capabilities", request_id="caps-1")
    response = worker.next_response("caps-1")
    assert response["ok"] is True
    result = response["result"]
    assert result["protocol"] == PROTOCOL_VERSION
    assert result["workerVersion"] == "0.1.0"
    asr = result["engines"]["asr"]
    assert asr["status"] == "available"
    assert asr["engine"] == "faster-whisper"
    assert asr["model"] == "large-v3-turbo"
    assert asr["defaultLanguage"] == "auto"
    language_codes = {language["code"] for language in asr["languages"]}
    assert {"auto", "zh", "en", "ja", "ko"}.issubset(language_codes)
    assert len(language_codes) > 2
    translation = result["engines"]["translation"]
    assert translation["status"] == "available"
    assert translation["defaultEngine"] == "ollama"
    assert translation["defaultTargetLanguage"] == "auto"
    assert translation["defaultUrl"].startswith("http://")
    target_codes = {language["code"] for language in translation["targetLanguages"]}
    assert {"auto", "zh", "en", "ja", "ko"}.issubset(target_codes)
    assert {engine["id"] for engine in translation["engines"]} == {"ollama", "local"}
    labels = {engine["id"]: engine["label"] for engine in translation["engines"]}
    assert labels["ollama"] == "Ollama 大模型翻译"
    assert labels["local"] == "本地引擎翻译（预留）"
    statuses = {engine["id"]: engine["status"] for engine in translation["engines"]}
    assert statuses == {"ollama": "available", "local": "planned"}


def test_unknown_method_keeps_worker_alive(worker: WorkerProcess) -> None:
    worker.request("does.not.exist", {"x": 1}, request_id="bad-1")
    response = worker.next_response("bad-1")
    assert response["ok"] is False
    assert response["id"] == "bad-1"
    assert response["error"]["code"] == "unknown_method"
    assert "does.not.exist" in response["error"]["message"]

    worker.request("ping", request_id="still-alive")
    assert worker.next_response("still-alive")["ok"] is True
    assert "does.not.exist" in worker.wait_for_stderr("unknown method")


def test_malformed_frames_get_errors_and_are_recoverable(worker: WorkerProcess) -> None:
    worker.send_raw(b"this is not json\n")
    bad_json = worker.next_frame()
    assert bad_json["id"] is None
    assert bad_json["ok"] is False
    assert bad_json["error"]["code"] == "invalid_json"

    worker.send_raw(encode({"id": "no-method"}) + b"\n")
    missing_method = worker.next_response("no-method")
    assert missing_method["ok"] is False
    assert missing_method["error"]["code"] == "invalid_request"

    worker.send_raw(encode({"id": "bad-params", "method": "ping", "params": []}) + b"\n")
    bad_params = worker.next_response("bad-params")
    assert bad_params["ok"] is False
    assert bad_params["error"]["code"] == "invalid_request"

    worker.send_raw(b'{"id": 42, "method": "ping"}\n')
    bad_id = worker.next_frame()
    assert bad_id["id"] is None
    assert bad_id["error"]["code"] == "invalid_request"

    worker.send_raw(b"\n   \n")
    worker.request("ping", request_id="after-errors")
    assert worker.next_response("after-errors")["ok"] is True
    assert "not valid JSON" in worker.wait_for_stderr("not valid JSON")


def test_shutdown_responds_then_exits_cleanly(worker: WorkerProcess) -> None:
    worker.request("shutdown", request_id="bye-1")
    response = worker.next_response("bye-1")
    assert response["ok"] is True
    assert response["result"] == {"stopping": True}
    assert worker.wait_exit() == 0


def test_stdout_carries_only_protocol_frames() -> None:
    lines = [
        encode({"id": "j1", "method": "capabilities", "params": {}}),
        encode({"id": "j2", "method": "no-such-method", "params": {}}),
        encode({"id": "j3", "method": "shutdown", "params": {}}),
    ]
    completed = subprocess.run(
        [sys.executable, "-m", "stt_worker"],
        input=b"".join(lines),
        capture_output=True,
        timeout=20,
        cwd=PROJECT_ROOT,
    )
    assert completed.returncode == 0
    frames = [
        json.loads(line)
        for line in completed.stdout.decode("utf-8").splitlines()
        if line.strip()
    ]
    assert frames[0]["event"] == "ready"
    assert [frame.get("id") for frame in frames[1:]] == ["j1", "j2", "j3"]
    assert [frame.get("ok") for frame in frames[1:]] == [True, False, True]
    assert completed.stderr  # worker logs go to stderr, never stdout


def test_encode_is_utf8_single_line() -> None:
    raw = encode({"text": "中文字幕"})
    assert raw.endswith(b"\n")
    assert raw.count(b"\n") == 1
    assert "中文字幕".encode("utf-8") in raw
    assert json.loads(raw.decode("utf-8")) == {"text": "中文字幕"}


def test_audio_list_devices(worker: WorkerProcess) -> None:
    worker.request("audio.listDevices", request_id="devices-1")
    response = worker.next_response("devices-1")
    assert response["ok"] is True
    result = response["result"]
    assert isinstance(result["devices"], list)
    assert result["defaultIndex"] is None or isinstance(result["defaultIndex"], int)
    for device in result["devices"]:
        assert isinstance(device["index"], int)
        assert isinstance(device["name"], str) and device["name"]
        assert isinstance(device["isDefault"], bool)
        assert isinstance(device["sampleRate"], int) and device["sampleRate"] > 0
        assert isinstance(device["channels"], int) and device["channels"] > 0
        assert "麦克风" not in device["name"]
    if not result["devices"]:
        pytest.skip("no WASAPI loopback devices on this machine")
    assert any(device["isDefault"] for device in result["devices"]) == (
        result["defaultIndex"] is not None
    )


def test_realtime_request_validation(worker: WorkerProcess) -> None:
    worker.request("session.start", {"language": "xx-not-a-language"}, request_id="bad-lang")
    bad_lang = worker.next_response("bad-lang")
    assert bad_lang["ok"] is False
    assert bad_lang["error"]["code"] == "unsupported_language"

    worker.request(
        "session.start",
        {"language": "zh", "deviceIndex": 999999},
        request_id="bad-device",
    )
    bad_device = worker.next_response("bad-device")
    assert bad_device["ok"] is False
    assert bad_device["error"]["code"] == "audio_device_unavailable"

    worker.request("session.start", {"language": "zh", "deviceIndex": "39"}, request_id="bad-type")
    bad_type = worker.next_response("bad-type")
    assert bad_type["ok"] is False
    assert bad_type["error"]["code"] == "invalid_params"

    # No session was started by the failed requests; stop must be idempotent.
    worker.request("session.stop", {}, request_id="stop-none")
    stop_none = worker.next_response("stop-none")
    assert stop_none["ok"] is True
    assert stop_none["result"] == {"stopped": True, "wasRunning": False}

    worker.request("ping", request_id="alive-after-errors")
    assert worker.next_response("alive-after-errors")["ok"] is True
