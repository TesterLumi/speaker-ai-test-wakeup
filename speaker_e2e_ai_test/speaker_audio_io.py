from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .audio_utils import ensure_demo_wav
from .models import AudioCase


@dataclass
class SpeakerAudioResult:
    trial_id: str
    input_audio_path: str
    response_audio_path: str
    response_transcript_hint: str
    sdk_metadata: dict[str, Any] = field(default_factory=dict)
    latency_ms: dict[str, int] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


class SpeakerAudioIO(Protocol):
    def run_audio_case(self, trial_id: str, audio_case: AudioCase, base_dir: Path) -> SpeakerAudioResult:
        ...


class MockSpeakerAudioIO:
    """Demo adapter: creates input/response WAV files and sidecar metadata."""

    def __init__(self, response_audio_dir: str | Path) -> None:
        self.response_audio_dir = Path(response_audio_dir)

    def run_audio_case(self, trial_id: str, audio_case: AudioCase, base_dir: Path) -> SpeakerAudioResult:
        input_audio_path = base_dir / audio_case.file
        ensure_demo_wav(input_audio_path, frequency_hz=440)

        response_audio_path = base_dir / self.response_audio_dir / f"{trial_id}_{audio_case.audio_id}_response.wav"
        response_text = self._mock_response_text(audio_case)
        ensure_demo_wav(response_audio_path, frequency_hz=660, duration_seconds=0.65)

        sidecar = {
            "trial_id": trial_id,
            "audio_id": audio_case.audio_id,
            "response_transcript": response_text,
            "note": "Mock sidecar thay cho ASR cua AI audio judge trong demo offline.",
        }
        response_audio_path.with_suffix(".json").write_text(
            json.dumps(sidecar, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        return SpeakerAudioResult(
            trial_id=trial_id,
            input_audio_path=str(input_audio_path),
            response_audio_path=str(response_audio_path),
            response_transcript_hint=response_text,
            sdk_metadata={
                "input_transcript": audio_case.transcript,
                "expected_intent": audio_case.expected_intent,
                "expected_tool": audio_case.expected_tool,
                "status": "success",
            },
            latency_ms={"playback": 450, "speaker_processing": 900, "response_recording": 650, "end_to_end": 2000},
            raw={"mock": True},
        )

    @staticmethod
    def _mock_response_text(audio_case: AudioCase) -> str:
        if audio_case.expected_intent == "set_volume":
            return "Đã chỉnh âm lượng."
        if audio_case.expected_intent == "get_weather":
            return "Hôm nay thời tiết mát, khoảng 27 độ."
        return "Đã thực hiện."


class HttpSpeakerAudioIO:
    """Adapter for a real speaker SDK/test tool that returns response audio."""

    def __init__(self, endpoint: str, timeout_seconds: int = 60) -> None:
        self.endpoint = endpoint
        self.timeout_seconds = timeout_seconds

    def run_audio_case(self, trial_id: str, audio_case: AudioCase, base_dir: Path) -> SpeakerAudioResult:
        try:
            import requests
        except ImportError as exc:
            raise RuntimeError("Install requests package to use audio_io.provider=http") from exc

        input_audio_path = base_dir / audio_case.file
        if not input_audio_path.exists():
            raise FileNotFoundError(f"Input audio not found: {input_audio_path}")

        payload = {
            "trial_id": trial_id,
            "audio_id": audio_case.audio_id,
            "audio_path": str(input_audio_path),
            "metadata": {
                "transcript": audio_case.transcript,
                "scenario": audio_case.scenario,
                "expected_intent": audio_case.expected_intent,
                "expected_tool": audio_case.expected_tool,
            },
        }
        response = requests.post(self.endpoint, json=payload, timeout=self.timeout_seconds)
        response.raise_for_status()
        data = response.json()

        response_audio_path = data.get("response_audio_path", "")
        response_audio_base64 = data.get("response_audio_base64")
        if response_audio_base64:
            response_dir = base_dir / "data" / "response_audio"
            response_dir.mkdir(parents=True, exist_ok=True)
            response_audio_path = str(response_dir / f"{trial_id}_{audio_case.audio_id}_response.wav")
            Path(response_audio_path).write_bytes(base64.b64decode(response_audio_base64))

        if not response_audio_path:
            raise ValueError("SDK response must include response_audio_path or response_audio_base64")

        return SpeakerAudioResult(
            trial_id=trial_id,
            input_audio_path=str(input_audio_path),
            response_audio_path=response_audio_path,
            response_transcript_hint=data.get("response_transcript_hint", ""),
            sdk_metadata=data.get("sdk_metadata", {}),
            latency_ms=data.get("latency_ms", {}),
            raw=data,
        )


def build_speaker_audio_io(config: dict[str, Any], response_audio_dir: str | Path) -> SpeakerAudioIO:
    provider = config.get("provider", "mock")
    if provider == "mock":
        return MockSpeakerAudioIO(response_audio_dir=response_audio_dir)
    if provider == "http":
        endpoint = config.get("endpoint")
        if not endpoint:
            raise ValueError("audio_io.endpoint is required when audio_io.provider=http")
        return HttpSpeakerAudioIO(endpoint=endpoint, timeout_seconds=int(config.get("timeout_seconds", 60)))
    raise ValueError(f"Unsupported audio_io.provider: {provider}")

