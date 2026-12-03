from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .models import AudioCase
from .speaker_audio_io import SpeakerAudioResult


@dataclass
class ResponseAudioJudgeScore:
    overall_score: int
    intelligibility_score: int
    naturalness_score: int
    conciseness_score: int
    correctness_score: int
    task_success: bool
    heard_transcript: str
    error_category: str
    reason: str
    raw: dict[str, Any] = field(default_factory=dict)


class ResponseAudioJudge(Protocol):
    def judge(self, audio_case: AudioCase, audio_result: SpeakerAudioResult) -> ResponseAudioJudgeScore:
        ...


class MockResponseAudioJudge:
    """Offline judge: reads response sidecar JSON as a stand-in for audio ASR."""

    def judge(self, audio_case: AudioCase, audio_result: SpeakerAudioResult) -> ResponseAudioJudgeScore:
        heard = audio_result.response_transcript_hint
        sidecar_path = Path(audio_result.response_audio_path).with_suffix(".json")
        if sidecar_path.exists():
            sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
            heard = sidecar.get("response_transcript", heard)

        concise = len(heard.split()) <= 16
        expected_style = audio_case.expected_response_style
        is_weather = expected_style == "natural_weather_answer"
        is_confirmation = expected_style == "short_confirmation"

        correctness = 5
        if is_confirmation and not any(word in heard.lower() for word in ["đã", "xong"]):
            correctness = 3
        if is_weather and not any(word in heard.lower() for word in ["thời tiết", "độ", "mát", "nắng", "mưa"]):
            correctness = 3

        overall = min(5, round((5 + (5 if concise else 3) + correctness) / 3))
        return ResponseAudioJudgeScore(
            overall_score=overall,
            intelligibility_score=5,
            naturalness_score=5 if heard else 1,
            conciseness_score=5 if concise else 3,
            correctness_score=correctness,
            task_success=correctness >= 4,
            heard_transcript=heard,
            error_category="none" if correctness >= 4 else "response_audio_ux",
            reason="Mock judge nghe phản hồi rõ, ngắn và phù hợp kỳ vọng." if correctness >= 4 else "Phản hồi audio cần kiểm tra lại.",
            raw={"mock": True, "sidecar": str(sidecar_path)},
        )


def build_response_audio_judge(config: dict[str, Any]) -> ResponseAudioJudge:
    provider = config.get("provider", "mock")
    if provider == "mock":
        return MockResponseAudioJudge()
    raise ValueError(
        f"Unsupported response_audio_judge.provider: {provider}. "
        "Add a real Gemini/OpenAI audio judge adapter here when API credentials are available."
    )

