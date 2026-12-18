"""Silent protocol/lifecycle checks for the Phase C worker (no audio playback).

Covers: start -> busy rejection -> stop -> restart in the same worker;
shutdown while a session is active; model-unavailable error path. All sessions
capture the allowed headphones loopback in silence; nothing is played.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from audio_common import ALLOWED_DEVICE_NAME
from realtime_console import SidecarClient, SidecarError

ROOT = Path(__file__).resolve().parents[1]


def _allowed_device(client: SidecarClient) -> dict:
    listing = client.request("audio.listDevices")
    device = next((d for d in listing["devices"] if d["name"] == ALLOWED_DEVICE_NAME), None)
    if device is None:
        raise RuntimeError(f"allowed headphones endpoint missing: {ALLOWED_DEVICE_NAME}")
    return device


def _start_session(client: SidecarClient, device: dict, language: str = "zh") -> str:
    result = client.request(
        "session.start",
        {"deviceIndex": device["index"], "deviceName": device["name"], "language": language},
    )
    session_id = result["sessionId"]
    state = client.wait_state(session_id, {"listening", "error"}, timeout=90)
    if state["state"] == "error":
        raise RuntimeError(f"session start error: {state.get('error')}")
    return session_id


def check_restart_and_busy() -> None:
    client = SidecarClient()
    try:
        client.wait_ready()
        device = _allowed_device(client)
        t0 = time.monotonic()
        first = _start_session(client, device)
        first_listen = time.monotonic() - t0
        busy = None
        try:
            client.request(
                "session.start",
                {"deviceIndex": device["index"], "deviceName": device["name"], "language": "zh"},
            )
        except SidecarError as exc:
            busy = exc.code
        assert busy == "session_busy", busy
        stop1 = client.request("session.stop")
        assert stop1 == {"stopped": True, "wasRunning": True}, stop1
        client.wait_state(first, {"stopped"}, timeout=10)
        time.sleep(0.3)

        t1 = time.monotonic()
        second = _start_session(client, device)
        second_listen = time.monotonic() - t1
        assert second != first
        stop2 = client.request("session.stop")
        assert stop2 == {"stopped": True, "wasRunning": True}, stop2
        client.wait_state(second, {"stopped"}, timeout=10)
        client.request("shutdown")
        client.proc.wait(timeout=10)
        assert client.proc.returncode == 0
        print(
            f"PASS restart_and_busy: first_listen={first_listen:.2f}s "
            f"second_listen={second_listen:.2f}s busy={busy} exit=0"
        )
    finally:
        client.close()


def check_shutdown_during_session() -> None:
    client = SidecarClient()
    try:
        client.wait_ready()
        device = _allowed_device(client)
        _start_session(client, device)
        result = client.request("shutdown", timeout=12)
        assert result == {"stopping": True}, result
        client.proc.wait(timeout=12)
        assert client.proc.returncode == 0
        print("PASS shutdown_during_session: stopped cleanly, exit=0")
    finally:
        client.close()


def check_model_unavailable() -> None:
    old = os.environ.get("STT_MODEL_DIR")
    os.environ["STT_MODEL_DIR"] = str(ROOT / "data" / "models" / "does-not-exist")
    client = SidecarClient()
    try:
        client.wait_ready()
        device = _allowed_device(client)
        result = client.request(
            "session.start",
            {"deviceIndex": device["index"], "deviceName": device["name"], "language": "zh"},
        )
        state = client.wait_state(result["sessionId"], {"error", "listening"}, timeout=30)
        assert state["state"] == "error", state
        assert state["error"]["code"] == "model_unavailable", state
        ping = client.request("ping")
        assert ping["pong"] is True
        client.request("shutdown")
        client.proc.wait(timeout=10)
        assert client.proc.returncode == 0
        print("PASS model_unavailable: error event delivered, worker stayed alive, exit=0")
    finally:
        client.close()
        if old is None:
            os.environ.pop("STT_MODEL_DIR", None)
        else:
            os.environ["STT_MODEL_DIR"] = old


def main() -> int:
    check_restart_and_busy()
    check_shutdown_during_session()
    check_model_unavailable()
    print("PHASE_C_CHECKS_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
