from __future__ import annotations

import argparse
import csv
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import load_config
from .e2e_evaluator import build_e2e_evaluator
from .e2e_manifest import load_home_context
from .e2e_models import E2EPlaybackResult, E2ETestCase, EvaluationResult
from .e2e_speaker_client import build_e2e_speaker_client


REPORT_FIELDS = [
    "sequence",
    "test_case_id",
    "audio_content",
    "audio_file",
    "expected_result",
    "heard_response",
    "gemini_evaluation",
    "status",
    "latency_ms",
    "mic_start_delay_ms",
    "command_gap_seconds",
    "reason",
    "error",
]


def _normalize(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r"[^\w\sÀ-ỹ]", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def _run_id() -> str:
    return datetime.now().strftime("run-demo-flow-%Y%m%d-%H%M%S")


def _case_from_step(step: dict[str, Any]) -> E2ETestCase:
    return E2ETestCase(
        test_case_id=step["test_case_id"],
        audio_file=step["audio_file"],
        utterance_text=step["audio_content"],
        test_type=step.get("test_type", "content_question"),
        expected_result=step.get("expected_result", ""),
        expected_device_state=step.get("expected_device_state", {}),
        required_answer_points=step.get("required_answer_points", []),
        notes=step.get("notes", ""),
    )


def _evaluate_step(
    step: dict[str, Any],
    playback: E2EPlaybackResult,
    evaluator: Any,
    home_context: dict[str, Any],
) -> tuple[EvaluationResult, str]:
    evaluation = evaluator.evaluate(_case_from_step(step), playback, home_context)
    heard_response = playback.response_text or evaluation.actual_result

    accepted = [_normalize(item) for item in step.get("accepted_responses", [])]
    if accepted:
        heard_normalized = _normalize(heard_response)
        matched = next((item for item in accepted if item and item in heard_normalized), None)
        if matched:
            evaluation.status = "PASS"
            evaluation.reason = f"Phản hồi khớp câu mong đợi: {matched}"
        else:
            evaluation.status = "FAIL"
            evaluation.reason = (
                "Phản hồi không khớp. "
                f"Mong đợi một trong: {', '.join(step['accepted_responses'])}"
            )
    return evaluation, heard_response


def run(config_path: str, flow_path: str) -> Path:
    config = load_config(config_path)
    config_dir = Path(config_path).resolve().parent.parent
    flow = json.loads(Path(flow_path).read_text(encoding="utf-8"))
    home_context = load_home_context(config_dir / config["paths"]["home_context"])
    client = build_e2e_speaker_client(config["speaker"])
    evaluator = build_e2e_evaluator(config["evaluator"])

    run_dir = config_dir / config["paths"].get("runs_dir", "data/runs") / _run_id()
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "run_config.json").write_text(
        json.dumps({"config": config, "flow": flow}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    executor = ThreadPoolExecutor(max_workers=1)
    pending: list[dict[str, Any]] = []
    max_command_interval_seconds = float(flow.get("max_command_interval_seconds", 30))
    inter_step_delay_seconds = float(flow.get("inter_step_delay_seconds", 0.5))
    evaluation_timeout_seconds = float(flow.get("evaluation_timeout_seconds", 30))
    previous_command_started_perf: float | None = None

    for sequence, step in enumerate(flow["steps"], start=1):
        print(f"\n[{sequence}/{len(flow['steps'])}] {step['test_case_id']} - {step['audio_content']}")
        case = _case_from_step(step)
        step_error = None
        playback = None
        try:
            playback = client.run_case(run_dir, case)
        except Exception as exc:
            step_error = str(exc)
            playback = E2EPlaybackResult(
                playback_started_at=datetime.now().isoformat(timespec="milliseconds"),
                response_started_at=None,
                latency_ms=None,
                response_audio_path=None,
                response_text="",
                actual_result="",
                error=f"{type(exc).__name__}: {exc}",
            )

        command_started_perf = playback.raw.get("command_started_perf")
        command_gap_seconds = None
        timing_violation = ""
        if isinstance(command_started_perf, (int, float)):
            if previous_command_started_perf is not None:
                command_gap_seconds = round(command_started_perf - previous_command_started_perf, 3)
                print(
                    f"  [Timing] Khoảng cách từ lệnh trước: {command_gap_seconds}s "
                    f"(giới hạn < {max_command_interval_seconds}s)"
                )
                if command_gap_seconds >= max_command_interval_seconds:
                    timing_violation = (
                        f"Khoảng cách giữa hai lệnh là {command_gap_seconds}s, "
                        f"vượt giới hạn {max_command_interval_seconds}s."
                    )
            previous_command_started_perf = float(command_started_perf)

        future = None
        immediate_evaluation = None
        if step_error:
            immediate_evaluation = EvaluationResult(status="ERROR", actual_result="", reason=step_error)
        else:
            print("  [Đánh giá AI] Đã gửi Gemini đánh giá nền; không chặn lệnh kế tiếp.")
            future = executor.submit(_evaluate_step, step, playback, evaluator, home_context)

        pending.append({
            "sequence": sequence,
            "step": step,
            "playback": playback,
            "future": future,
            "evaluation": immediate_evaluation,
            "command_gap_seconds": command_gap_seconds,
            "timing_violation": timing_violation,
        })

        if step_error:
            print(f"  [Flow] Dừng do lỗi thu/phát audio: {step_error}")
            break

        if sequence < len(flow["steps"]):
            print(
                f"  [Flow] Phát lệnh kế tiếp sau {inter_step_delay_seconds}s "
                "để giữ phiên trợ lý hoạt động."
            )
            time.sleep(inter_step_delay_seconds)

    print("\n--- THU THẬP KẾT QUẢ GEMINI SAU KHI ĐÃ PHÁT XONG FLOW ---")
    results: list[dict[str, Any]] = []
    for item in pending:
        sequence = item["sequence"]
        step = item["step"]
        playback = item["playback"]
        future = item["future"]
        if future is None:
            evaluation = item["evaluation"]
            heard_response = ""
        else:
            try:
                evaluation, heard_response = future.result(timeout=evaluation_timeout_seconds)
            except FutureTimeoutError:
                evaluation = EvaluationResult(
                    status="ERROR",
                    actual_result="",
                    reason=f"Gemini không trả kết quả trong {evaluation_timeout_seconds}s.",
                )
                heard_response = ""
            except Exception as exc:
                evaluation = EvaluationResult(status="ERROR", actual_result="", reason=f"Gemini error: {exc}")
                heard_response = ""

        if item["timing_violation"]:
            evaluation.status = "FAIL"
            evaluation.reason = f"{item['timing_violation']} {evaluation.reason}".strip()

        result = {
            "sequence": sequence,
            "test_case_id": step["test_case_id"],
            "audio_content": step["audio_content"],
            "audio_file": step["audio_file"],
            "expected_result": step.get("expected_result", ""),
            "heard_response": heard_response,
            "gemini_evaluation": evaluation.reason,
            "status": evaluation.status,
            "latency_ms": playback.latency_ms,
            "mic_start_delay_ms": playback.raw.get("mic_start_delay_ms"),
            "command_gap_seconds": item["command_gap_seconds"],
            "reason": evaluation.reason,
            "error": playback.error or "",
            "response_audio_path": playback.response_audio_path,
            "total_score": evaluation.total_score,
            "evaluation": evaluation.__dict__,
        }
        results.append(result)
        (run_dir / "case_logs").mkdir(exist_ok=True)
        (run_dir / "case_logs" / f"{step['test_case_id']}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"[{sequence}/{len(flow['steps'])}] {step['test_case_id']}: {evaluation.status}")
        print(f"  -> Nghe thấy: \"{heard_response}\"")
        print(f"  -> {evaluation.reason}")

    executor.shutdown(wait=False, cancel_futures=True)

    (run_dir / "report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    with (run_dir / "report.csv").open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=REPORT_FIELDS)
        writer.writeheader()
        writer.writerows({field: result.get(field, "") for field in REPORT_FIELDS} for result in results)

    summary = {
        "total_steps_configured": len(flow["steps"]),
        "total_steps_executed": len(results),
        "passed": sum(result["status"] == "PASS" for result in results),
        "failed_or_stopped": any(result["status"] != "PASS" for result in results),
        "flow_completed": len(results) == len(flow["steps"]) and all(result["status"] == "PASS" for result in results),
        "max_command_interval_seconds": max_command_interval_seconds,
        "max_observed_command_gap_seconds": max(
            (result["command_gap_seconds"] for result in results if result.get("command_gap_seconds") is not None),
            default=None,
        ),
        "max_mic_start_delay_ms": max(
            (result["mic_start_delay_ms"] for result in results if result.get("mic_start_delay_ms") is not None),
            default=None,
        ),
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Run dir: {run_dir}")
    print(f"CSV report: {run_dir / 'report.csv'}")
    print(f"JSON report: {run_dir / 'report.json'}")
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the sequential Lumi demo conversation flow.")
    parser.add_argument("--config", default="configs/config.demo-flow.json")
    parser.add_argument("--flow", default="data/demo_flow.json")
    args = parser.parse_args()
    run(args.config, args.flow)


if __name__ == "__main__":
    main()
