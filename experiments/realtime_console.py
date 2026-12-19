"""Headless acceptance client for the production realtime sidecar (Phase C/D).

Starts ``python -m stt_worker``, selects the user's headphones loopback
endpoint (2- Realtek(R) Audio; hard-coded safety allow-list), starts a session,
optionally plays a TTS fixture through the same headphones, and prints the
session/subtitle events. No C++/QML is required; this exercises the real worker
and protocol (the C++ event path is checked separately with --realtime-probe).

Examples:
    # silent loopback, useful for no-hallucination / soak check
    uv run python experiments/realtime_console.py --language zh --seconds 30

    # play zh fixture on headphones, capture it back through loopback
    uv run python experiments/realtime_console.py --language zh --play data/samples/zh_mixed.wav

    # same, with Ollama translation of final subtitles
    uv run python experiments/realtime_console.py --language zh --play data/samples/zh_mixed.wav \
        --translate-to auto --ollama-model llama3.2:3b
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import psutil

from audio_common import (
    ALLOWED_DEVICE_NAME,
    PlaybackSession,
    load_pcm,
    matching_output_device,
    resolve_loopback,
)

ROOT = Path(__file__).resolve().parents[1]


def _worker_tree_rss_bytes(root_pid: int) -> int:
    """RSS of the venv launcher plus its actual Python child (and descendants)."""

    try:
        root = psutil.Process(root_pid)
        total = 0
        for process in [root, *root.children(recursive=True)]:
            try:
                total += process.memory_info().rss
            except psutil.Error:
                pass
        return total
    except psutil.Error:
        return 0


class WorkerGoneError(RuntimeError):
    pass


class SidecarError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class SidecarClient:
    """Minimal JSON-lines client with separate response/event queues."""

    def __init__(self, *, verbose: bool = False) -> None:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env.setdefault("STT_WORKER_LOG_LEVEL", "INFO")
        self.verbose = verbose
        self.proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "stt_worker"],
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        assert self.proc.stdin and self.proc.stdout and self.proc.stderr
        self.responses: queue.Queue[dict | None] = queue.Queue()
        self.events: queue.Queue[dict | None] = queue.Queue()
        self.stderr_lines: list[str] = []
        self._next_id = 0
        self._threads = [
            threading.Thread(target=self._read_stdout, daemon=True),
            threading.Thread(target=self._read_stderr, daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def _read_stdout(self) -> None:
        try:
            for line in self.proc.stdout:  # type: ignore[union-attr]
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    message = {"event": "__console_parse_error__", "data": {"line": line}}
                if "event" in message:
                    self.events.put(message)
                else:
                    self.responses.put(message)
        finally:
            self.responses.put(None)
            self.events.put(None)

    def _read_stderr(self) -> None:
        try:
            for line in self.proc.stderr:  # type: ignore[union-attr]
                line = line.rstrip("\r\n")
                self.stderr_lines.append(line)
                if self.verbose:
                    print(f"[worker stderr] {line}", file=sys.stderr, flush=True)
        except Exception:
            pass

    def wait_ready(self, timeout: float = 20.0) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("worker did not emit ready")
            event = self.next_event(timeout=remaining)
            if event.get("event") == "ready":
                return event
            raise RuntimeError(f"unexpected first event: {event}")

    def request(self, method: str, params: dict | None = None, timeout: float = 15.0) -> Any:
        self._next_id += 1
        request_id = f"c{self._next_id}"
        message = {"id": request_id, "method": method, "params": params or {}}
        self.proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")  # type: ignore[union-attr]
        self.proc.stdin.flush()  # type: ignore[union-attr]
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"no response to {method}")
            try:
                response = self.responses.get(timeout=remaining)
            except queue.Empty:
                raise TimeoutError(f"no response to {method}") from None
            if response is None:
                raise WorkerGoneError(f"worker exited before responding to {method}")
            if response.get("id") != request_id:
                # Not expected for sequential requests; keep for debugging.
                raise RuntimeError(f"unexpected response id {response.get('id')} (wanted {request_id})")
            if not response.get("ok"):
                error = response.get("error", {})
                raise SidecarError(
                    str(error.get("code", "unknown_error")),
                    str(error.get("message", "request failed")),
                )
            return response.get("result")

    def next_event(self, timeout: float) -> dict:
        try:
            event = self.events.get(timeout=max(0.0, timeout))
        except queue.Empty:
            raise TimeoutError("no event before timeout") from None
        if event is None:
            raise WorkerGoneError("worker closed stdout")
        return event

    def wait_state(self, session_id: str, wanted: set[str], timeout: float = 60.0) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"session {session_id} never reached {sorted(wanted)}")
            event = self.next_event(timeout=remaining)
            if event.get("event") == "session.state":
                data = event.get("data", {})
                if data.get("sessionId") == session_id and data.get("state") in wanted:
                    return data

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)


def _allowed_device(client: SidecarClient) -> dict:
    listing = client.request("audio.listDevices", timeout=15)
    devices = listing.get("devices", [])
    match = next((d for d in devices if d.get("name") == ALLOWED_DEVICE_NAME), None)
    if match is None:
        raise RuntimeError(
            f"required test headphones endpoint not found: {ALLOWED_DEVICE_NAME!r}; "
            f"available={[d.get('name') for d in devices]}"
        )
    return match


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--language", default="zh", help="auto | zh | en | ja | ko | ...")
    parser.add_argument("--seconds", type=float, default=None, help="session duration (silence if no --play)")
    parser.add_argument("--play", default=None, help="WAV fixture to play on headphones")
    parser.add_argument("--out", default=None, help="optional JSON file for events/summary")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--no-require-finals", action="store_true")
    parser.add_argument(
        "--translate-to",
        default=None,
        help="enable translation: target language code, 'auto' (zh<->en), or 'off'",
    )
    parser.add_argument("--ollama-model", default=None, help="Ollama model when translating")
    parser.add_argument("--ollama-url", default=None, help="Ollama base URL override")
    parser.add_argument(
        "--require-translations",
        action="store_true",
        help="exit 4 when translation is enabled but no translation.final arrives",
    )
    args = parser.parse_args()
    translation_enabled = args.translate_to is not None and args.translate_to.lower() != "off"

    play_path = Path(args.play).resolve() if args.play else None
    if play_path is not None and not play_path.is_file():
        print(f"fixture not found: {play_path}", file=sys.stderr)
        return 2

    pre_roll = 0.5
    post_roll = 1.2
    play_duration = 0.0
    if play_path is not None:
        audio, sr = load_pcm(play_path)
        play_duration = len(audio) / sr
        duration = args.seconds if args.seconds is not None else pre_roll + play_duration + post_roll
    else:
        duration = args.seconds if args.seconds is not None else 15.0

    client = SidecarClient(verbose=args.verbose)
    worker_pid = client.proc.pid
    timeline: list[dict] = []
    session_id = None
    playback: PlaybackSession | None = None
    error: str | None = None
    listening_mono = None
    playback_start_mono = None
    final_count = 0
    partial_count = 0
    translation_count = 0
    translation_error_count = 0
    start_rss = None
    peak_rss = None
    rss_timeline: list[dict] = []
    last_rss_sample = 0.0
    started = time.monotonic()
    try:
        client.wait_ready(timeout=20)
        device = _allowed_device(client)
        print(f"[console] worker ready; device=[{device['index']}] {device['name']}", flush=True)
        start_rss = _worker_tree_rss_bytes(worker_pid)
        peak_rss = start_rss
        rss_timeline.append({"mono": time.monotonic(), "mb": round(start_rss / 1048576, 1)})
        last_rss_sample = time.monotonic()

        start_params: dict[str, Any] = {
            "deviceIndex": device["index"],
            "deviceName": device["name"],
            "language": args.language,
        }
        if translation_enabled:
            translation_params: dict[str, Any] = {
                "enabled": True,
                "engine": "ollama",
                "model": args.ollama_model or "",
                "targetLanguage": args.translate_to,
            }
            if args.ollama_url:
                translation_params["url"] = args.ollama_url
            start_params["translation"] = translation_params
            print(
                f"[console] translation -> {args.translate_to} model={args.ollama_model or '(none)'} "
                f"url={args.ollama_url or 'default'}",
                flush=True,
            )
        result = client.request("session.start", start_params, timeout=15)
        session_id = result["sessionId"]
        print(f"[console] session.start -> {session_id} state={result['state']}", flush=True)

        listening = client.wait_state(session_id, {"listening", "error"}, timeout=90)
        if listening["state"] == "error":
            err = listening.get("error", {})
            raise RuntimeError(f"session failed to start: {err.get('code')}: {err.get('message')}")
        listening_mono = time.monotonic()
        print(
            f"[state] listening device={listening.get('device')!r} "
            f"language={listening.get('language')} asrDevice={listening.get('asrDevice')}",
            flush=True,
        )

        if play_path is not None:
            playback = PlaybackSession(
                play_path,
                output_device_index=matching_output_device(resolve_loopback("test")),
                pre_roll=pre_roll,
            )
            playback.start()
            print(f"[console] playback -> headphones: {play_path.name} ({play_duration:.2f}s + pre/post)", flush=True)

        deadline = listening_mono + duration
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            mono_now = time.monotonic()
            if mono_now - last_rss_sample >= 2.0:
                try:
                    rss_now = _worker_tree_rss_bytes(worker_pid)
                    peak_rss = max(peak_rss or 0, rss_now)
                    rss_timeline.append({"mono": mono_now, "mb": round(rss_now / 1048576, 1)})
                except Exception:
                    pass
                last_rss_sample = mono_now
            try:
                event = client.next_event(timeout=min(remaining, 0.5))
            except TimeoutError:
                if playback_start_mono is None and playback is not None and playback.timings.get("start"):
                    playback_start_mono = playback.timings["start"]
                try:
                    rss_now = _worker_tree_rss_bytes(worker_pid)
                    peak_rss = max(peak_rss or 0, rss_now)
                    mono_now = time.monotonic()
                    if mono_now - last_rss_sample >= 2.0:
                        rss_timeline.append({"mono": mono_now, "mb": round(rss_now / 1048576, 1)})
                        last_rss_sample = mono_now
                except Exception:
                    pass
                continue
            mono = time.monotonic()
            name = event.get("event")
            data = event.get("data", {})
            timeline.append({"name": name, "data": data, "mono": mono})
            if name == "session.state":
                print(f"[state] {data.get('state')} {data.get('error') or ''}".rstrip(), flush=True)
                if data.get("state") == "error":
                    error = f"{data.get('error', {}).get('code')}: {data.get('error', {}).get('message')}"
                    break
            elif name == "subtitle.partial":
                partial_count += 1
                print(f"[partial u={data.get('utteranceId')} r={data.get('revision')}] {data.get('text')}", flush=True)
            elif name == "subtitle.final":
                final_count += 1
                print(f"[final u={data.get('utteranceId')}] {data.get('text')}", flush=True)
            elif name == "translation.final":
                translation_count += 1
                cached = " cached" if data.get("cached") else ""
                print(
                    f"[translation u={data.get('utteranceId')} "
                    f"{data.get('sourceLanguage')}->{data.get('targetLanguage')} "
                    f"{data.get('latencyMs')}ms{cached}] {data.get('text')}",
                    flush=True,
                )
            elif name == "translation.error":
                translation_error_count += 1
                print(
                    f"[translation.error u={data.get('utteranceId')}] "
                    f"{data.get('code')}: {data.get('message')}",
                    flush=True,
                )
            else:
                if args.verbose:
                    print(f"[event] {name} {data}", flush=True)

        if playback is not None:
            playback.join(timeout=10)
            if playback.errors:
                raise RuntimeError(f"headphone playback failed: {playback.errors[0]}")
            playback_start_mono = playback.timings.get("start", playback_start_mono)
            playback.close()
            playback = None

        if error is None:
            stop_result = client.request("session.stop", timeout=15)
            print(f"[console] session.stop -> {stop_result}", flush=True)
            # Collect the terminal state event(s) briefly.
            try:
                while True:
                    event = client.next_event(timeout=2.0)
                    name = event.get("event")
                    data = event.get("data", {})
                    timeline.append({"name": name, "data": data, "mono": time.monotonic()})
                    if name == "session.state" and data.get("state") == "stopped":
                        print(f"[state] stopped", flush=True)
                        break
                    if name == "subtitle.final":
                        final_count += 1
                        print(f"[final u={data.get('utteranceId')}] {data.get('text')}", flush=True)
                    elif name == "translation.final":
                        translation_count += 1
                        cached = " cached" if data.get("cached") else ""
                        print(
                            f"[translation u={data.get('utteranceId')} "
                            f"{data.get('sourceLanguage')}->{data.get('targetLanguage')} "
                            f"{data.get('latencyMs')}ms{cached}] {data.get('text')}",
                            flush=True,
                        )
                    elif name == "translation.error":
                        translation_error_count += 1
                        print(
                            f"[translation.error u={data.get('utteranceId')}] "
                            f"{data.get('code')}: {data.get('message')}",
                            flush=True,
                        )
            except (TimeoutError, WorkerGoneError):
                pass
            client.request("shutdown", timeout=10)
            try:
                client.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
        print(f"[console] ERROR: {error}", file=sys.stderr, flush=True)
        try:
            if session_id is not None:
                client.request("session.stop", timeout=8)
            client.request("shutdown", timeout=8)
        except Exception:
            pass
    finally:
        if playback is not None:
            try:
                playback.close()
            except Exception:
                pass
        try:
            peak_rss = max(peak_rss or 0, _worker_tree_rss_bytes(worker_pid))
        except Exception:
            pass
        client.close()

    origin = playback_start_mono or listening_mono or started
    events_out = []
    for item in timeline:
        events_out.append(
            {
                "t": round(item["mono"] - origin, 3),
                "event": item["name"],
                "data": item["data"],
            }
        )
    summary = {
        "phase": "D" if translation_enabled else "C",
        "language": args.language,
        "play": str(play_path) if play_path else None,
        "duration": duration,
        "playback_start_mono": playback_start_mono,
        "listen_start_offset": (
            round(playback_start_mono - listening_mono, 3)
            if playback_start_mono and listening_mono
            else None
        ),
        "finals": final_count,
        "partials": partial_count,
        "translation": {
            "enabled": translation_enabled,
            "target": args.translate_to if translation_enabled else None,
            "model": args.ollama_model if translation_enabled else None,
            "finals": translation_count,
            "errors": translation_error_count,
        },
        "worker_rss_start_mb": round((start_rss or 0) / 1048576, 1),
        "worker_rss_peak_mb": round((peak_rss or 0) / 1048576, 1),
        "exit_code": client.proc.returncode,
        "error": error,
        "events": events_out,
        "rss_timeline": [
            {"t": round(item["mono"] - origin, 1), "mb": item["mb"]} for item in rss_timeline
        ],
        "rss_timeline_note": "worker process tree RSS (venv launcher + Python child), sampled ~every 2s",
        "worker_stderr_tail": client.stderr_lines[-20:],
    }
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[console] saved {out_path}", flush=True)

    print(
        f"[console] finals={final_count} partials={partial_count} "
        + (
            f"translations={translation_count} translation_errors={translation_error_count} "
            if translation_enabled
            else ""
        )
        +
        f"rss_start={summary['worker_rss_start_mb']}MB rss_peak={summary['worker_rss_peak_mb']}MB "
        f"exit={client.proc.returncode}",
        flush=True,
    )
    if error is not None:
        return 1
    if play_path is not None and final_count == 0 and not args.no_require_finals:
        print("[console] ERROR: playback produced no final subtitles", file=sys.stderr)
        return 3
    if translation_enabled and args.require_translations and translation_count == 0:
        print("[console] ERROR: translation enabled but no translation.final arrived", file=sys.stderr)
        return 4
    print("CONSOLE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
