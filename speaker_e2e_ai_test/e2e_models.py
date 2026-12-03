from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


TestType = Literal["device_control", "scene_activation", "home_info_question", "content_question"]
TestStatus = Literal["PASS", "FAIL", "INCONCLUSIVE", "TIMEOUT", "ERROR", "NEEDS_REVIEW"]


@dataclass
class E2ETestCase:
    test_case_id: str
    audio_file: str
    utterance_text: str
    test_type: TestType
    expected_result: str
    expected_device_state: dict[str, Any] = field(default_factory=dict)
    expected_scene: str | None = None
    required_answer_points: list[str] = field(default_factory=list)
    notes: str = ""
    inferred_fields: list[str] = field(default_factory=list)


@dataclass
class E2EPlaybackResult:
    playback_started_at: str
    response_started_at: str | None
    latency_ms: int | None
    response_audio_path: str | None
    response_text: str
    actual_result: str
    actual_device_state: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass
class EvaluationResult:
    status: TestStatus
    actual_result: str
    reason: str
    truthfulness_score: int | None = None
    key_points_score: int | None = None
    relevance_score: int | None = None
    context_score: int | None = None
    clarity_score: int | None = None
    total_score: int | None = None
    missing_or_wrong_info: list[str] = field(default_factory=list)
    evaluator_raw: dict[str, Any] = field(default_factory=dict)

