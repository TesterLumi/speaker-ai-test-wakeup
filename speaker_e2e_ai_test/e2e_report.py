from __future__ import annotations

import csv
import json
from pathlib import Path
from statistics import mean
from typing import Any


CSV_FIELDS = [
    "run_id",
    "test_case_id",
    "audio_file",
    "utterance_text",
    "test_type",
    "playback_started_at",
    "response_started_at",
    "latency_ms",
    "response_text",
    "response_audio_path",
    "expected_result",
    "actual_result",
    "truthfulness_score",
    "key_points_score",
    "relevance_score",
    "context_score",
    "clarity_score",
    "total_score",
    "status",
    "reason",
    "error",
]


def write_case_log(run_dir: Path, result: dict[str, Any]) -> None:
    case_dir = run_dir / "case_logs"
    case_dir.mkdir(parents=True, exist_ok=True)
    path = case_dir / f"{result['test_case_id']}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def write_reports(run_dir: Path, results: list[dict[str, Any]]) -> tuple[Path, Path, Path]:
    json_path = run_dir / "report.json"
    csv_path = run_dir / "report.csv"
    summary_path = run_dir / "summary.json"

    json_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for item in results:
            writer.writerow({field: item.get(field, "") for field in CSV_FIELDS})

    summary = build_summary(results)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return json_path, csv_path, summary_path


def build_summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    statuses = {status: 0 for status in ["PASS", "FAIL", "INCONCLUSIVE", "TIMEOUT", "ERROR", "NEEDS_REVIEW"]}
    for item in results:
        statuses[item.get("status", "ERROR")] = statuses.get(item.get("status", "ERROR"), 0) + 1

    latencies = [item["latency_ms"] for item in results if isinstance(item.get("latency_ms"), int)]
    content_scores = [
        item["total_score"]
        for item in results
        if item.get("test_type") in ("home_info_question", "content_question") and isinstance(item.get("total_score"), int)
    ]
    review_cases = [
        item["test_case_id"]
        for item in results
        if item.get("status") in ("FAIL", "INCONCLUSIVE", "TIMEOUT", "ERROR", "NEEDS_REVIEW")
    ]

    return {
        "total_cases": total,
        "statuses": statuses,
        "pass_rate": round(statuses.get("PASS", 0) / total * 100, 2) if total else 0,
        "content_average_score": round(mean(content_scores), 2) if content_scores else None,
        "latency_ms": {
            "average": round(mean(latencies), 2) if latencies else None,
            "min": min(latencies) if latencies else None,
            "max": max(latencies) if latencies else None,
        },
        "cases_need_review": review_cases,
    }

