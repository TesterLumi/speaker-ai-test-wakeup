from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .config import load_config, load_manifest, load_plan
from .response_audio_judge import build_response_audio_judge
from .speaker_audio_io import build_speaker_audio_io


def run(config_path: str, plan_path: str) -> list[dict]:
    config = load_config(config_path)
    base_dir = Path(config_path).resolve().parent.parent
    manifest = load_manifest(base_dir / config["paths"]["manifest"])
    plan = load_plan(base_dir / plan_path if not Path(plan_path).is_absolute() else plan_path)

    response_audio_dir = config["paths"].get("response_audio_dir", "data/response_audio")
    audio_io = build_speaker_audio_io(config.get("audio_io", {}), response_audio_dir=response_audio_dir)
    judge = build_response_audio_judge(config.get("response_audio_judge", {}))

    logs_dir = base_dir / config["paths"]["logs_dir"]
    reports_dir = base_dir / config["paths"]["reports_dir"]
    logs_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict] = []
    plan_id = plan.get("plan_id", "audio-demo")
    for index, audio_id in enumerate(plan["audio_ids"], start=1):
        audio_case = manifest[audio_id]
        trial_id = f"{plan_id}-audio-{index:04d}"

        audio_result = audio_io.run_audio_case(trial_id, audio_case, base_dir)
        judge_score = judge.judge(audio_case, audio_result)

        result = {
            "trial_id": trial_id,
            "audio_case": asdict(audio_case),
            "audio_result": asdict(audio_result),
            "response_audio_judge_score": asdict(judge_score),
        }
        (logs_dir / f"{trial_id}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        results.append(result)

        status = "PASS" if judge_score.task_success else "FAIL"
        print(
            f"{trial_id} {audio_id} {status} "
            f"audio_score={judge_score.overall_score} heard='{judge_score.heard_transcript}'"
        )

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_report = reports_dir / f"audio-demo-report-{stamp}.json"
    csv_report = reports_dir / f"audio-demo-report-{stamp}.csv"
    json_report.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    with csv_report.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "trial_id",
                "audio_id",
                "input_audio_path",
                "response_audio_path",
                "heard_transcript",
                "overall_score",
                "task_success",
                "error_category",
                "end_to_end_latency_ms",
            ],
        )
        writer.writeheader()
        for item in results:
            writer.writerow(
                {
                    "trial_id": item["trial_id"],
                    "audio_id": item["audio_case"]["audio_id"],
                    "input_audio_path": item["audio_result"]["input_audio_path"],
                    "response_audio_path": item["audio_result"]["response_audio_path"],
                    "heard_transcript": item["response_audio_judge_score"]["heard_transcript"],
                    "overall_score": item["response_audio_judge_score"]["overall_score"],
                    "task_success": item["response_audio_judge_score"]["task_success"],
                    "error_category": item["response_audio_judge_score"]["error_category"],
                    "end_to_end_latency_ms": item["audio_result"]["latency_ms"].get("end_to_end", ""),
                }
            )

    print(f"JSON report: {json_report}")
    print(f"CSV report: {csv_report}")
    return results


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/config.phase1-audio-demo.json")
    parser.add_argument("--plan", default="data/test_plan_smoke.json")
    args = parser.parse_args()
    run(args.config, args.plan)


if __name__ == "__main__":
    main()

