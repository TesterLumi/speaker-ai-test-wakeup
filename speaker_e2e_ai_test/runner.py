from __future__ import annotations

import argparse
from pathlib import Path

from .ai_judge import build_ai_judge
from .config import load_config, load_manifest, load_plan
from .models import TrialResult
from .report import write_reports, write_trial_log
from .rule_scorer import RuleScorer
from .sdk_adapter import build_sdk_adapter


def run(config_path: str, plan_path: str) -> list[TrialResult]:
    config = load_config(config_path)
    base_dir = Path(config_path).resolve().parent.parent

    manifest_path = base_dir / config["paths"]["manifest"]
    plan = load_plan(base_dir / plan_path if not Path(plan_path).is_absolute() else plan_path)
    manifest = load_manifest(manifest_path)

    sdk = build_sdk_adapter(config.get("sdk", {}))
    scorer = RuleScorer(
        max_end_to_end_latency_ms=int(config.get("scoring", {}).get("max_end_to_end_latency_ms", 2500))
    )
    ai_judge = None
    if config.get("scoring", {}).get("enable_ai_judge", True):
        ai_judge = build_ai_judge(config.get("ai_judge", {}))

    results: list[TrialResult] = []
    plan_id = plan.get("plan_id", "plan")
    logs_dir = base_dir / config["paths"]["logs_dir"]

    for index, audio_id in enumerate(plan["audio_ids"], start=1):
        if audio_id not in manifest:
            raise KeyError(f"audio_id not found in manifest: {audio_id}")
        trial_id = f"{plan_id}-{index:04d}"
        audio_case = manifest[audio_id]

        sdk_result = sdk.run_audio_case(trial_id, audio_case)
        rule_score = scorer.score(audio_case, sdk_result)
        ai_score = ai_judge.judge(audio_case, sdk_result, rule_score) if ai_judge else None

        result = TrialResult(
            trial_id=trial_id,
            audio_case=audio_case,
            sdk_result=sdk_result,
            rule_score=rule_score,
            ai_judge_score=ai_score,
        )
        write_trial_log(result, logs_dir)
        results.append(result)

        status = "PASS" if rule_score.passed else "FAIL"
        print(f"{trial_id} {audio_id} {status} rule={rule_score.score} ai={ai_score.overall_score if ai_score else '-'}")

    json_path, csv_path = write_reports(results, base_dir / config["paths"]["reports_dir"])
    print(f"JSON report: {json_path}")
    print(f"CSV report: {csv_path}")
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/config.example.yaml")
    parser.add_argument("--plan", default="data/test_plan_smoke.json")
    args = parser.parse_args()
    run(args.config, args.plan)


if __name__ == "__main__":
    main()

