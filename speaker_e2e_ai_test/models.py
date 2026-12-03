from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AudioCase:
    audio_id: str
    file: str
    transcript: str
    language: str
    accent: str
    speaker_gender: str
    scenario: str
    noise: str
    distance: str
    expected_intent: str
    expected_slots: dict[str, Any]
    expected_tool: dict[str, Any]
    expected_response_style: str


@dataclass
class SdkResult:
    asr_text: str
    intent: str
    slots: dict[str, Any]
    tool_call: dict[str, Any]
    assistant_response: str
    device_state_before: dict[str, Any] = field(default_factory=dict)
    device_state_after: dict[str, Any] = field(default_factory=dict)
    latency_ms: dict[str, int] = field(default_factory=dict)
    status: str = "success"
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class RuleScore:
    passed: bool
    score: int
    checks: dict[str, bool]
    error_category: str
    reasons: list[str]


@dataclass
class AiJudgeScore:
    overall_score: int
    naturalness_score: int
    conciseness_score: int
    response_correctness_score: int
    context_score: int
    task_success: bool
    error_category: str
    reason: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class TrialResult:
    trial_id: str
    audio_case: AudioCase
    sdk_result: SdkResult
    rule_score: RuleScore
    ai_judge_score: AiJudgeScore | None

