from __future__ import annotations

import json
import os
from typing import Any, Protocol

from .models import AiJudgeScore, AudioCase, RuleScore, SdkResult


class AiJudge(Protocol):
    def judge(self, audio_case: AudioCase, sdk_result: SdkResult, rule_score: RuleScore) -> AiJudgeScore:
        ...


def build_judge_payload(audio_case: AudioCase, sdk_result: SdkResult, rule_score: RuleScore) -> dict[str, Any]:
    return {
        "user_audio_metadata": {
            "audio_id": audio_case.audio_id,
            "transcript": audio_case.transcript,
            "language": audio_case.language,
            "accent": audio_case.accent,
            "speaker_gender": audio_case.speaker_gender,
            "scenario": audio_case.scenario,
            "noise": audio_case.noise,
            "distance": audio_case.distance,
        },
        "expected": {
            "intent": audio_case.expected_intent,
            "slots": audio_case.expected_slots,
            "tool": audio_case.expected_tool,
            "response_style": audio_case.expected_response_style,
        },
        "actual": {
            "asr_text": sdk_result.asr_text,
            "intent": sdk_result.intent,
            "slots": sdk_result.slots,
            "tool_call": sdk_result.tool_call,
            "assistant_response": sdk_result.assistant_response,
            "device_state_after": sdk_result.device_state_after,
            "latency_ms": sdk_result.latency_ms,
            "status": sdk_result.status,
        },
        "rule_score": {
            "passed": rule_score.passed,
            "score": rule_score.score,
            "checks": rule_score.checks,
            "error_category": rule_score.error_category,
            "reasons": rule_score.reasons,
        },
    }


JUDGE_SYSTEM_PROMPT = """
You are an evaluator for a Vietnamese smart speaker assistant.
Score only the assistant response quality and conversational UX.
Do not override deterministic rule_score for tool correctness or latency.
Return only JSON with:
overall_score, naturalness_score, conciseness_score, response_correctness_score,
context_score, task_success, error_category, reason.
Scores are integers from 1 to 5.
error_category must be one of:
none, asr, nlu, tool_call, device_execution, latency, response_ux, unknown.
""".strip()


class MockAiJudge:
    def judge(self, audio_case: AudioCase, sdk_result: SdkResult, rule_score: RuleScore) -> AiJudgeScore:
        response = sdk_result.assistant_response.strip()
        concise = len(response.split()) <= 16
        score = 5 if rule_score.passed and concise else 3
        if not response:
            score = 1
        return AiJudgeScore(
            overall_score=score,
            naturalness_score=score,
            conciseness_score=5 if concise else 2,
            response_correctness_score=5 if rule_score.passed else 2,
            context_score=5 if rule_score.passed else 2,
            task_success=rule_score.passed,
            error_category=rule_score.error_category,
            reason="Mock judge: response is concise and rule score passed." if score >= 4 else "Mock judge: review needed.",
            raw={"mock": True},
        )


class OpenAiJudge:
    def __init__(self, model: str, timeout_seconds: int = 60) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError("Install openai package to use ai_judge.provider=openai") from exc
        self.client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
        self.model = model
        self.timeout_seconds = timeout_seconds

    def judge(self, audio_case: AudioCase, sdk_result: SdkResult, rule_score: RuleScore) -> AiJudgeScore:
        payload = build_judge_payload(audio_case, sdk_result, rule_score)
        completion = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            response_format={"type": "json_object"},
            timeout=self.timeout_seconds,
        )
        data = json.loads(completion.choices[0].message.content or "{}")
        return _score_from_dict(data)


class GeminiJudge:
    def __init__(self, model: str, timeout_seconds: int = 60) -> None:
        try:
            from google import genai
        except ImportError as exc:
            raise RuntimeError("Install google-genai package to use ai_judge.provider=gemini") from exc
        self.client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))
        self.model = model
        self.timeout_seconds = timeout_seconds

    def judge(self, audio_case: AudioCase, sdk_result: SdkResult, rule_score: RuleScore) -> AiJudgeScore:
        payload = build_judge_payload(audio_case, sdk_result, rule_score)
        prompt = JUDGE_SYSTEM_PROMPT + "\n\nInput JSON:\n" + json.dumps(payload, ensure_ascii=False)
        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config={"response_mime_type": "application/json"},
        )
        data = json.loads(response.text or "{}")
        return _score_from_dict(data)


def _score_from_dict(data: dict[str, Any]) -> AiJudgeScore:
    return AiJudgeScore(
        overall_score=int(data.get("overall_score", 1)),
        naturalness_score=int(data.get("naturalness_score", 1)),
        conciseness_score=int(data.get("conciseness_score", 1)),
        response_correctness_score=int(data.get("response_correctness_score", 1)),
        context_score=int(data.get("context_score", 1)),
        task_success=bool(data.get("task_success", False)),
        error_category=str(data.get("error_category", "unknown")),
        reason=str(data.get("reason", "")),
        raw=data,
    )


def build_ai_judge(config: dict[str, Any]) -> AiJudge:
    provider = config.get("provider", "mock")
    model = config.get("model", "mock-judge")
    timeout_seconds = int(config.get("timeout_seconds", 60))
    if provider == "mock":
        return MockAiJudge()
    if provider == "openai":
        return OpenAiJudge(model=model, timeout_seconds=timeout_seconds)
    if provider == "gemini":
        return GeminiJudge(model=model, timeout_seconds=timeout_seconds)
    raise ValueError(f"Unsupported ai_judge.provider: {provider}")

