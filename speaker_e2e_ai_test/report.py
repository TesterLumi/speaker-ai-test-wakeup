from __future__ import annotations

import csv
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .models import TrialResult


def write_reports(results: list[TrialResult], reports_dir: str | Path) -> tuple[Path, Path]:
    out_dir = Path(reports_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = out_dir / f"report-{stamp}.json"
    csv_path = out_dir / f"report-{stamp}.csv"

    json_path.write_text(
        json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "trial_id",
                "audio_id",
                "scenario",
                "expected_intent",
                "actual_intent",
                "rule_passed",
                "rule_score",
                "rule_error_category",
                "ai_overall_score",
                "ai_error_category",
                "end_to_end_latency_ms",
                "assistant_response",
            ],
        )
        writer.writeheader()
        for r in results:
            writer.writerow(
                {
                    "trial_id": r.trial_id,
                    "audio_id": r.audio_case.audio_id,
                    "scenario": r.audio_case.scenario,
                    "expected_intent": r.audio_case.expected_intent,
                    "actual_intent": r.sdk_result.intent,
                    "rule_passed": r.rule_score.passed,
                    "rule_score": r.rule_score.score,
                    "rule_error_category": r.rule_score.error_category,
                    "ai_overall_score": r.ai_judge_score.overall_score if r.ai_judge_score else "",
                    "ai_error_category": r.ai_judge_score.error_category if r.ai_judge_score else "",
                    "end_to_end_latency_ms": r.sdk_result.latency_ms.get("end_to_end", ""),
                    "assistant_response": r.sdk_result.assistant_response,
                }
            )
    return json_path, csv_path


def write_trial_log(result: TrialResult, logs_dir: str | Path) -> Path:
    out_dir = Path(logs_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{result.trial_id}.json"
    path.write_text(json.dumps(asdict(result), ensure_ascii=False, indent=2), encoding="utf-8")
    return path

