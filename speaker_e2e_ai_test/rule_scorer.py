from __future__ import annotations

from typing import Any

from .models import AudioCase, RuleScore, SdkResult


def _normalize(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip().lower()
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize(v) for v in value]
    return value


def _contains_expected(actual: dict[str, Any], expected: dict[str, Any]) -> bool:
    actual_n = _normalize(actual)
    expected_n = _normalize(expected)
    for key, expected_value in expected_n.items():
        if key not in actual_n:
            return False
        actual_value = actual_n[key]
        if isinstance(expected_value, dict):
            if not isinstance(actual_value, dict):
                return False
            if not _contains_expected(actual_value, expected_value):
                return False
        elif actual_value != expected_value:
            return False
    return True


class RuleScorer:
    def __init__(self, max_end_to_end_latency_ms: int = 2500) -> None:
        self.max_end_to_end_latency_ms = max_end_to_end_latency_ms

    def score(self, audio_case: AudioCase, sdk_result: SdkResult) -> RuleScore:
        checks: dict[str, bool] = {}
        reasons: list[str] = []

        checks["sdk_status_success"] = sdk_result.status == "success"
        checks["intent_match"] = _normalize(sdk_result.intent) == _normalize(audio_case.expected_intent)
        checks["slots_match"] = _contains_expected(sdk_result.slots, audio_case.expected_slots)
        checks["tool_name_match"] = _normalize(sdk_result.tool_call.get("name")) == _normalize(audio_case.expected_tool.get("name"))
        checks["tool_args_match"] = _contains_expected(
            sdk_result.tool_call.get("arguments", {}),
            audio_case.expected_tool.get("arguments", {}),
        )
        checks["non_empty_response"] = bool(sdk_result.assistant_response.strip())

        end_to_end = sdk_result.latency_ms.get("end_to_end")
        checks["latency_ok"] = isinstance(end_to_end, int) and end_to_end <= self.max_end_to_end_latency_ms

        for name, ok in checks.items():
            if not ok:
                reasons.append(f"{name} failed")

        error_category = "none"
        if not checks["sdk_status_success"]:
            error_category = "sdk"
        elif not checks["intent_match"] or not checks["slots_match"]:
            error_category = "nlu"
        elif not checks["tool_name_match"] or not checks["tool_args_match"]:
            error_category = "tool_call"
        elif not checks["latency_ok"]:
            error_category = "latency"
        elif not checks["non_empty_response"]:
            error_category = "response_ux"

        passed = all(checks.values())
        score = round(sum(1 for ok in checks.values() if ok) / len(checks) * 100)
        return RuleScore(
            passed=passed,
            score=score,
            checks=checks,
            error_category=error_category,
            reasons=reasons,
        )

