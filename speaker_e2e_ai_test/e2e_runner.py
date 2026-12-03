from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import load_config
from .e2e_evaluator import build_e2e_evaluator
from .e2e_manifest import load_e2e_manifest, load_home_context
from .e2e_models import E2EPlaybackResult, EvaluationResult
from .e2e_report import write_case_log, write_reports
from .e2e_speaker_client import build_e2e_speaker_client


def _new_run_id() -> str:
    return datetime.now().strftime("run-%Y%m%d-%H%M%S")


def _error_playback(message: str) -> E2EPlaybackResult:
    now = datetime.now().isoformat(timespec="milliseconds")
    return E2EPlaybackResult(
        playback_started_at=now,
        response_started_at=None,
        latency_ms=None,
        response_audio_path=None,
        response_text="",
        actual_result="",
        error=message,
    )


def _error_evaluation(message: str) -> EvaluationResult:
    return EvaluationResult(status="ERROR", actual_result="", reason=message)


def _flatten_result(run_id: str, case: Any, playback: E2EPlaybackResult, evaluation: EvaluationResult) -> dict[str, Any]:
    heard_text = playback.response_text or str(evaluation.evaluator_raw.get("transcript", ""))
    return {
        "run_id": run_id,
        "test_case_id": case.test_case_id,
        "audio_file": case.audio_file,
        "utterance_text": case.utterance_text,
        "test_type": case.test_type,
        "playback_started_at": playback.playback_started_at,
        "response_started_at": playback.response_started_at,
        "latency_ms": playback.latency_ms,
        "response_text": heard_text,
        "response_audio_path": playback.response_audio_path,
        "expected_result": case.expected_result,
        "actual_result": evaluation.actual_result or playback.actual_result,
        "truthfulness_score": evaluation.truthfulness_score,
        "key_points_score": evaluation.key_points_score,
        "relevance_score": evaluation.relevance_score,
        "context_score": evaluation.context_score,
        "clarity_score": evaluation.clarity_score,
        "total_score": evaluation.total_score,
        "status": evaluation.status,
        "reason": evaluation.reason,
        "error": playback.error,
        "case": asdict(case),
        "playback": asdict(playback),
        "evaluation": asdict(evaluation),
    }


def run(config_path: str, only_type: str | None = None, only_case: str | None = None) -> list[dict[str, Any]]:
    config = load_config(config_path)
    base_dir = Path(config_path).resolve().parent.parent
    run_id = _new_run_id()
    run_dir = base_dir / config["paths"].get("runs_dir", "data/runs") / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    manifest_path = base_dir / config["paths"]["manifest"]
    home_context_path = base_dir / config["paths"]["home_context"]
    cases = load_e2e_manifest(manifest_path, base_dir=base_dir)
    home_context = load_home_context(home_context_path)

    if only_type:
        cases = [case for case in cases if case.test_type == only_type]
    if only_case:
        cases = [case for case in cases if case.test_case_id == only_case]

    client = build_e2e_speaker_client(config.get("speaker", config.get("audio_io", {})))
    evaluator = build_e2e_evaluator(config.get("evaluator", {}))

    (run_dir / "run_config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    results: list[dict[str, Any]] = []

    for index, case in enumerate(cases, start=1):
        print(f"[{index}/{len(cases)}] {case.test_case_id} - {case.utterance_text}")
        try:
            playback = client.run_case(run_dir, case)
        except Exception as exc:
            playback = _error_playback(f"{type(exc).__name__}: {exc}")

        try:
            evaluation = evaluator.evaluate(case, playback, home_context)
        except Exception as exc:
            evaluation = _error_evaluation(f"Evaluator error: {type(exc).__name__}: {exc}")

        result = _flatten_result(run_id, case, playback, evaluation)
        write_case_log(run_dir, result)
        results.append(result)
        print(f"  -> {evaluation.status}: {evaluation.reason}")

    json_report, csv_report, summary_report = write_reports(run_dir, results)
    print(f"Run dir: {run_dir}")
    print(f"JSON report: {json_report}")
    print(f"CSV report: {csv_report}")
    print(f"Summary: {summary_report}")
    return results


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/config.e2e-tool-demo.json")
    parser.add_argument("--only-type", default=None)
    parser.add_argument("--only-case", default=None)
    args = parser.parse_args()
    run(args.config, only_type=args.only_type, only_case=args.only_case)


if __name__ == "__main__":
    main()

