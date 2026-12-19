"""Text-level real-Ollama smoke test for Phase D translation.

This does not open audio devices or play sound. It runs a real SessionManager
with a small fake audio/ASR source (no microphone/loopback, no Whisper), so the
same session event wiring and TranslationQueue used by the sidecar are
exercised against a real local Ollama model.

Examples:
    uv run python experiments/translate_probe.py --model llama3.2:3b
    uv run python experiments/translate_probe.py --model llama3.2:3b --scenario en-zh
    uv run python experiments/translate_probe.py --model missing-model --scenario zh-en
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from stt_worker.audio import LoopbackDevice  # noqa: E402
from stt_worker.session import SessionManager  # noqa: E402
from stt_worker.translation import (  # noqa: E402
    OllamaTranslator,
    TranslationConfig,
    TranslationError,
    default_ollama_url,
)


SCENARIOS: dict[str, dict[str, Any]] = {
    "zh-en": {
        "source": "zh",
        "target": "auto",
        "texts": [
            "大家好，欢迎来到今天的科技节目。",
            "今天我们要聊的是人工智能和实时字幕。",
            "语音只在本机处理，不会上传云端。",
        ],
    },
    "en-zh": {
        "source": "en",
        "target": "auto",
        "texts": [
            "Hello everyone, and welcome to today's technology podcast.",
            "Today we are talking about artificial intelligence and real-time subtitles.",
            "Thank you for listening, and see you next time.",
        ],
    },
}

PROBE_DEVICE = LoopbackDevice(
    index=0, name="probe (fake audio; no capture)", sample_rate=16000, channels=1, is_default=True
)


class ProbeAudio:
    def __enter__(self) -> "ProbeAudio":
        return self

    def read_chunk(self):
        time.sleep(0.01)
        return np.zeros(1600, dtype=np.float32)

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class ProbeEngine:
    def __init__(self, texts: list[str], language: str) -> None:
        self.device = "probe-fake-asr"
        self._pending = [
            {
                "type": "final",
                "utteranceId": f"u{index}",
                "text": text,
                "language": language,
            }
            for index, text in enumerate(texts, start=1)
        ]

    def feed(self, chunk) -> list[dict[str, Any]]:
        events = self._pending
        self._pending = []
        return events

    def finish(self) -> list[dict[str, Any]]:
        return []


class Collector:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self.events: list[tuple[float, str, dict[str, Any]]] = []

    def emit(self, name: str, data: dict[str, Any]) -> None:
        with self._cond:
            self.events.append((time.monotonic(), name, dict(data)))
            self._cond.notify_all()

    def snapshot(self) -> list[tuple[float, str, dict[str, Any]]]:
        with self._cond:
            return list(self.events)

    def wait_terminal(self, expected: int, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                terminal = sum(
                    1
                    for _, name, _ in self.events
                    if name in ("translation.final", "translation.error")
                )
                if terminal >= expected:
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(remaining)

    def wait_stopped(self, timeout: float = 3.0) -> bool:
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                if any(
                    name == "session.state" and data.get("state") == "stopped"
                    for _, name, data in self.events
                ):
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(remaining)


def run_scenario(
    name: str,
    scenario: dict[str, Any],
    *,
    model: str,
    url: str,
    timeout_s: float,
    out_path: Path | None,
) -> tuple[dict[str, Any], bool]:
    collector = Collector()
    config = TranslationConfig(
        enabled=True,
        engine="ollama",
        model=model,
        target_language=scenario["target"],
        url=url,
    )
    translator = OllamaTranslator(url=url, timeout_s=timeout_s)
    texts = scenario["texts"]
    manager = SessionManager(
        emit_event=collector.emit,
        engine_factory=lambda language: ProbeEngine(texts, scenario["source"]),
        audio_factory=lambda device: ProbeAudio(),
        translator_factory=lambda cfg: translator,
        translation_shutdown_grace_s=2.0,
    )
    session = manager.create_session(PROBE_DEVICE, "auto", translation=config)
    wall_start = time.monotonic()
    session.start()
    completed = collector.wait_terminal(len(texts), timeout=timeout_s * 3 + 10)
    stop_ok = False
    stop_error: str | None = None
    try:
        stop_ok = bool(manager.stop(timeout=5.0))
    except Exception as exc:  # noqa: BLE001
        stop_error = f"{type(exc).__name__}: {exc}"
    stopped = collector.wait_stopped()
    wall_s = time.monotonic() - wall_start

    raw_events = collector.snapshot()
    origin = wall_start
    events_out = [
        {"t": round(ts - origin, 3), "event": event_name, "data": data}
        for ts, event_name, data in raw_events
    ]
    final_events = [data for _, event_name, data in raw_events if event_name == "subtitle.final"]
    translations = [data for _, event_name, data in raw_events if event_name == "translation.final"]
    errors = [data for _, event_name, data in raw_events if event_name == "translation.error"]
    result = {
        "scenario": name,
        "source": scenario["source"],
        "target": scenario["target"],
        "model": model,
        "url": url,
        "wall_s": round(wall_s, 3),
        "completed": completed,
        "session_stop_ok": stop_ok,
        "session_stopped": stopped,
        "stop_error": stop_error,
        "subtitle_finals": len(final_events),
        "finals": len(translations),
        "errors": len(errors),
        "events": events_out,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    for event in events_out:
        data = event["data"]
        if event["event"] == "subtitle.final":
            print(f"[final u={data.get('utteranceId')} lang={data.get('language')}] {data.get('text')}", flush=True)
        elif event["event"] == "translation.final":
            cached = " cached" if data.get("cached") else ""
            print(
                f"[translation {data.get('sourceLanguage')}->{data.get('targetLanguage')} "
                f"u={data.get('utteranceId')} total={data.get('latencyMs')}ms "
                f"queue={data.get('queueWaitMs')}ms service={data.get('serviceMs')}ms{cached}] "
                f"{data.get('text')}",
                flush=True,
            )
        elif event["event"] == "translation.error":
            print(
                f"[translation.error u={data.get('utteranceId')}] "
                f"{data.get('code')}: {data.get('message')}",
                flush=True,
            )
    print(
        f"[probe {name}] subtitle_finals={len(final_events)} translations={len(translations)} "
        f"errors={len(errors)} wall={wall_s:.2f}s completed={completed} "
        f"stopped={stopped} stop_ok={stop_ok}",
        flush=True,
    )
    ok = completed and len(translations) == len(texts) and not errors and stopped and stop_ok
    return result, ok


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="llama3.2:3b")
    parser.add_argument("--scenario", choices=["both", *SCENARIOS], default="both")
    parser.add_argument("--url", default=default_ollama_url())
    parser.add_argument("--timeout", type=float, default=90.0, help="per-request Ollama timeout seconds")
    parser.add_argument(
        "--out",
        default=str(ROOT / "data" / "runs" / "phase_d_translate_probe.json"),
        help="JSON output path; pass an empty string to skip",
    )
    parser.add_argument("--list-models", action="store_true")
    args = parser.parse_args()

    try:
        models = OllamaTranslator(url=args.url, timeout_s=min(args.timeout, 10.0)).list_models()
    except TranslationError as exc:
        print(f"[probe] cannot list Ollama models: {exc.code}: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[probe] cannot list Ollama models: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    names = [item["name"] for item in models]
    print(f"[probe] ollama url={args.url} models={', '.join(names) if names else '(none)'}", flush=True)
    if args.list_models:
        print(json.dumps(models, ensure_ascii=False, indent=2))
        return 0
    if args.model not in names:
        print(f"[probe] WARNING: model {args.model!r} is not installed", file=sys.stderr)

    scenario_names = list(SCENARIOS) if args.scenario == "both" else [args.scenario]
    out_path = Path(args.out) if args.out else None
    results: list[dict[str, Any]] = []
    all_ok = True
    for name in scenario_names:
        result, ok = run_scenario(
            name,
            SCENARIOS[name],
            model=args.model,
            url=args.url,
            timeout_s=args.timeout,
            out_path=out_path if len(scenario_names) == 1 else None,
        )
        results.append(result)
        all_ok = all_ok and ok

    if out_path is not None and len(scenario_names) != 1:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(
                {
                    "model": args.model,
                    "url": args.url,
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    if out_path is not None:
        print(f"[probe] saved {out_path}", flush=True)
    if all_ok:
        print("TRANSLATE_PROBE_OK")
        return 0
    print("TRANSLATE_PROBE_FAILED", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
