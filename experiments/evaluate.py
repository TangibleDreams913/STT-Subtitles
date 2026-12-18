"""Score Phase B run logs: accuracy, completion latency, stability indicators.

Reads data/samples/fixtures.json and data/runs/*.json; writes
data/runs/summary.json and prints a compact table plus per-sentence mappings.

Latency definition:
  final_completion_lag = time of the last final matched to a reference sentence
                         minus the reference sentence's end time (fixture clock).
  first_visible_delay  = first partial time minus first reference sentence start.
The fixture timing comes from the TTS clip boundaries (see build_fixtures.py), so
these are approximate human-scale latencies, not phonetic alignments.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"


def norm_chars(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    chars = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat.startswith(("P", "Z", "S", "C")):
            continue
        chars.append(ch)
    return "".join(chars)


def norm_words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).lower()
    return re.findall(r"[a-z0-9]+", text)


def score_accuracy(lang: str, ref_text: str, hyp_text: str) -> dict:
    if lang == "zh":
        ref, hyp = norm_chars(ref_text), norm_chars(hyp_text)
        distance = Levenshtein.distance(ref, hyp)
        return {
            "metric": "CER",
            "error_rate": round(distance / max(len(ref), 1), 4),
            "edits": int(distance),
            "ref_units": len(ref),
            "hyp_units": len(hyp),
            "unit": "characters (punctuation/whitespace removed, lowercase)",
        }
    ref_words, hyp_words = norm_words(ref_text), norm_words(hyp_text)
    distance = Levenshtein.distance(ref_words, hyp_words)
    return {
        "metric": "WER",
        "error_rate": round(distance / max(len(ref_words), 1), 4),
        "edits": int(distance),
        "ref_units": len(ref_words),
        "hyp_units": len(hyp_words),
        "unit": "words (punctuation/whitespace removed, lowercase)",
    }


def evaluate_run(run: dict, fixture: dict) -> dict:
    lang = run["fixture"]
    ref_sentences = fixture["sentences"]
    ref_text = "".join(s["text"] for s in ref_sentences)
    events = run["events"]
    finals = [e for e in events if e["type"] == "final"]
    partials = [e for e in events if e["type"] == "partial"]
    hyp_text = "".join(e["text"] for e in finals)

    accuracy = score_accuracy(lang, ref_text, hyp_text)

    # Match each final to the reference sentence with the best partial-ratio.
    matched: dict[int, list[dict]] = {i: [] for i in range(len(ref_sentences))}
    unmatched = []
    for final in finals:
        scores = [
            (i, fuzz.partial_ratio(norm_chars(final["text"]), norm_chars(s["text"])))
            for i, s in enumerate(ref_sentences)
        ]
        best_i, best_score = max(scores, key=lambda pair: pair[1])
        if best_score >= 50:
            matched[best_i].append({"t": final["t"], "score": round(best_score, 1), "text": final["text"]})
        else:
            unmatched.append({"t": final["t"], "text": final["text"], "best_score": round(best_score, 1)})

    sentence_latency = []
    for i, sentence in enumerate(ref_sentences):
        items = sorted(matched[i], key=lambda item: item["t"])
        completion = items[-1]["t"] if items else None
        sentence_latency.append(
            {
                "index": i + 1,
                "ref_end": sentence["end"],
                "matched_finals": items,
                "completion_time": completion,
                "final_completion_lag": round(completion - sentence["end"], 3) if completion is not None else None,
            }
        )

    lags = [s["final_completion_lag"] for s in sentence_latency if s["final_completion_lag"] is not None]
    lags_sorted = sorted(lags)
    mean_lag = round(sum(lags) / len(lags), 3) if lags else None
    median_lag = round(lags_sorted[len(lags_sorted) // 2], 3) if lags else None
    p95_lag = round(lags_sorted[min(len(lags_sorted) - 1, int(0.95 * (len(lags_sorted) - 1)))], 3) if lags else None
    first_visible_delay = round(partials[0]["t"] - ref_sentences[0]["start"], 3) if partials else None
    first_partial_t = round(partials[0]["t"], 3) if partials else None

    dup_finals = sum(
        1
        for a, b in zip(finals, finals[1:])
        if norm_chars(a["text"]) == norm_chars(b["text"])
    )
    hyp_len = len(norm_chars(hyp_text))
    ref_len = len(norm_chars(ref_text))
    summary = {
        "engine": run["engine"],
        "engine_detail": run.get("engine_detail"),
        "fixture": lang,
        "source": run["source"],
        "accuracy": accuracy,
        "final_segments": len(finals),
        "partial_updates": len(partials),
        "duplicate_consecutive_finals": dup_finals,
        "norm_hyp_to_ref_length_ratio": round(hyp_len / max(ref_len, 1), 3),
        "reference_sentences": len(ref_sentences),
        "sentences_with_final": sum(1 for s in sentence_latency if s["completion_time"] is not None),
        "first_partial_t": first_partial_t,
        "first_visible_delay_from_speech_start": first_visible_delay,
        "final_completion_lag_mean": mean_lag,
        "final_completion_lag_median": median_lag,
        "final_completion_lag_p95": p95_lag,
        "final_completion_lag_min": min(lags) if lags else None,
        "final_completion_lag_max": max(lags) if lags else None,
        "per_sentence_latency": sentence_latency,
        "unmatched_finals": unmatched,
        "meta": run["meta"],
        "source_final_text": " | ".join(e["text"] for e in finals),
    }
    return summary


def main() -> int:
    fixtures = json.loads((ROOT / "data" / "samples" / "fixtures.json").read_text(encoding="utf-8"))
    run_paths = sorted(RUNS.glob("*.json"))
    run_paths = [p for p in run_paths if p.name != "summary.json"]
    summaries = []
    for path in run_paths:
        run = json.loads(path.read_text(encoding="utf-8"))
        if "events" not in run or run.get("fixture") not in fixtures:
            continue
        summary = evaluate_run(run, fixtures[run["fixture"]])
        summary["run_file"] = str(path.relative_to(ROOT))
        summaries.append(summary)

    summaries.sort(key=lambda s: (s["fixture"], s["source"], s["engine"], str(s["engine_detail"])))
    output = RUNS / "summary.json"
    output.write_text(json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8")

    header = (
        f"{'fixture':8} {'source':10} {'engine':14} {'model':16} {'err':>7} {'finals':>6} "
        f"{'parts':>5} {'vis_delay':>9} {'final_lag avg':>13} {'p95':>6} {'rtf':>6} {'RSS MB':>7}"
    )
    print(header)
    print("-" * len(header))
    for s in summaries:
        model = s["engine_detail"] or "-"
        print(
            f"{s['fixture']:8} {s['source']:10} {s['engine']:14} {model:16} "
            f"{s['accuracy']['error_rate']:>7.3f} {s['final_segments']:>6} {s['partial_updates']:>5} "
            f"{str(s['first_visible_delay_from_speech_start']):>9} "
            f"{str(s['final_completion_lag_mean']):>13} {str(s['final_completion_lag_p95']):>6} "
            f"{s['meta']['compute_rtf']:>6} {s['meta']['peak_rss_mb']:>7}"
        )
    print(f"\nsummary -> {output}")

    print("\nPer-sentence completion lags (seconds after reference sentence end):")
    for s in summaries:
        lags = [item["final_completion_lag"] for item in s["per_sentence_latency"]]
        print(f"- {s['fixture']} {s['source']} {s['engine']}{('/' + str(s['engine_detail'])) if s['engine_detail'] else ''}: {lags}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
