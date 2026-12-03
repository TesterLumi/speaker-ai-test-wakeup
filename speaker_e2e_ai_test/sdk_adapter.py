from __future__ import annotations

import json
from typing import Any, Protocol

from .models import AudioCase, SdkResult


class SpeakerSdkAdapter(Protocol):
    def run_audio_case(self, trial_id: str, audio_case: AudioCase) -> SdkResult:
        ...


class MockSpeakerSdkAdapter:
    """Offline SDK mock de demo luong end-to-end."""

    def run_audio_case(self, trial_id: str, audio_case: AudioCase) -> SdkResult:
        tool = audio_case.expected_tool
        response = "Da thuc hien."
        if audio_case.expected_response_style == "natural_weather_answer":
            response = "Hom nay troi mat, nhiet do khoang 27 do."
        elif audio_case.expected_intent == "set_volume":
            response = "Da chinh am luong."

        after = {"status": "ok"}
        args = tool.get("arguments", {})
        if "features" in args:
            after.update(args["features"])
        if "level" in args:
            after["level"] = args["level"]

        return SdkResult(
            asr_text=audio_case.transcript,
            intent=audio_case.expected_intent,
            slots=dict(audio_case.expected_slots),
            tool_call=json.loads(json.dumps(tool)),
            assistant_response=response,
            device_state_before={"status": "unknown"},
            device_state_after=after,
            latency_ms={"asr": 220, "nlu": 80, "model": 450, "device_execution": 180, "end_to_end": 930},
            status="success",
            raw={"mock": True, "trial_id": trial_id},
        )


class HttpSpeakerSdkAdapter:
    def __init__(self, endpoint: str, timeout_seconds: int = 60) -> None:
        self.endpoint = endpoint
        self.timeout_seconds = timeout_seconds

    def run_audio_case(self, trial_id: str, audio_case: AudioCase) -> SdkResult:
        try:
            import requests
        except ImportError as exc:
            raise RuntimeError("Install requests package to use sdk.provider=http") from exc

        payload = {
            "trial_id": trial_id,
            "audio_path": audio_case.file,
            "metadata": {
                "audio_id": audio_case.audio_id,
                "transcript": audio_case.transcript,
                "scenario": audio_case.scenario,
                "accent": audio_case.accent,
                "noise": audio_case.noise,
                "distance": audio_case.distance,
            },
        }
        resp = requests.post(self.endpoint, json=payload, timeout=self.timeout_seconds)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return SdkResult(
            asr_text=data.get("asr_text", ""),
            intent=data.get("intent", ""),
            slots=data.get("slots", {}),
            tool_call=data.get("tool_call", {}),
            assistant_response=data.get("assistant_response", ""),
            device_state_before=data.get("device_state_before", {}),
            device_state_after=data.get("device_state_after", {}),
            latency_ms=data.get("latency_ms", {}),
            status=data.get("status", "unknown"),
            raw=data,
        )


def build_sdk_adapter(config: dict[str, Any]) -> SpeakerSdkAdapter:
    provider = config.get("provider", "mock")
    if provider == "mock":
        return MockSpeakerSdkAdapter()
    if provider == "http":
        endpoint = config.get("endpoint")
        if not endpoint:
            raise ValueError("sdk.endpoint is required when sdk.provider=http")
        return HttpSpeakerSdkAdapter(
            endpoint=endpoint,
            timeout_seconds=int(config.get("timeout_seconds", 60)),
        )
    raise ValueError(f"Unsupported sdk.provider: {provider}")

