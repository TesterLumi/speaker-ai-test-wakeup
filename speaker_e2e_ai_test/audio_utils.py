from __future__ import annotations

import math
import wave
from pathlib import Path


def ensure_demo_wav(path: str | Path, frequency_hz: int = 440, duration_seconds: float = 0.45) -> Path:
    """Create a small mono PCM WAV file if it does not already exist."""
    wav_path = Path(path)
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    if wav_path.exists():
        return wav_path

    sample_rate = 16_000
    amplitude = 9_000
    total_samples = int(sample_rate * duration_seconds)

    with wave.open(str(wav_path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(sample_rate)
        frames = bytearray()
        for i in range(total_samples):
            sample = int(amplitude * math.sin(2 * math.pi * frequency_hz * i / sample_rate))
            frames.extend(sample.to_bytes(2, byteorder="little", signed=True))
        f.writeframes(bytes(frames))

    return wav_path

