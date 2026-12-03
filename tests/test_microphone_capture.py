import wave
from pathlib import Path

from speaker_e2e_ai_test.e2e_models import E2ETestCase
from speaker_e2e_ai_test.e2e_speaker_client import LocalPlaybackE2ESpeakerClient, _pcm16_rms


class FakeRawInputStream:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = iter(chunks)

    def read(self, frames: int) -> tuple[bytes, bool]:
        return next(self.chunks), False


class OrderedFakeStream:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    def start(self) -> None:
        self.events.append("mic_start")

    def stop(self) -> None:
        self.events.append("mic_stop")

    def close(self) -> None:
        self.events.append("mic_close")


class OrderedFakeProcess:
    returncode = 0

    def __init__(self, events: list[str]) -> None:
        self.events = events

    def wait(self, timeout: int) -> int:
        self.events.append("playback_wait_finished")
        return 0

    def poll(self) -> int:
        return 0


def test_pcm16_rms_detects_silence_and_speech() -> None:
    assert _pcm16_rms(b"\x00\x00" * 10) == 0
    assert _pcm16_rms((1000).to_bytes(2, "little", signed=True) * 10) == 1000


def test_microphone_capture_writes_response_wav(tmp_path: Path) -> None:
    loud = (1200).to_bytes(2, "little", signed=True) * 1600
    silent = b"\x00\x00" * 1600
    stream = FakeRawInputStream([loud, silent, silent])
    client = LocalPlaybackE2ESpeakerClient(
        response_audio_mode="microphone",
        microphone_sample_rate=16000,
        microphone_speech_threshold=500,
        microphone_silence_stop_seconds=0.2,
    )
    case = E2ETestCase(
        test_case_id="TC_MIC_001",
        audio_file="unused.wav",
        utterance_text="bật đèn",
        test_type="device_control",
        expected_result="Đèn được bật.",
    )

    output = client._record_microphone_response(tmp_path, case, stream)

    assert output.exists()
    with wave.open(str(output), "rb") as wav_file:
        assert wav_file.getframerate() == 16000
        assert wav_file.getnchannels() == 1
        assert wav_file.getnframes() == 4800


def test_run_case_starts_microphone_after_configured_playback_delay(tmp_path: Path, monkeypatch) -> None:
    events: list[str] = []
    run_dir = tmp_path / "data" / "runs" / "run-001"
    run_dir.mkdir(parents=True)
    (tmp_path / "input.mp3").write_bytes(b"audio")
    response_path = run_dir / "response_audio" / "response.wav"
    response_path.parent.mkdir()
    response_path.write_bytes(b"response")

    client = LocalPlaybackE2ESpeakerClient(
        response_audio_mode="microphone",
        microphone_start_after_playback_seconds=0.0,
    )
    stream = OrderedFakeStream(events)
    process = OrderedFakeProcess(events)
    monkeypatch.setattr(client, "_select_output_device", lambda: events.append("output_selected"))
    monkeypatch.setattr(client, "_resolve_input_device", lambda: (1, "Test microphone"))
    monkeypatch.setattr(
        client,
        "_open_microphone_stream",
        lambda device, start: events.append(f"mic_prepared_start={start}") or stream,
    )
    monkeypatch.setattr(
        client,
        "_start_playback_async",
        lambda path: events.append("playback_started") or process,
    )
    monkeypatch.setattr(
        client,
        "_record_microphone_response_live",
        lambda **kwargs: events.append("response_recorded") or response_path,
    )
    case = E2ETestCase(
        test_case_id="TC_ORDER_001",
        audio_file="input.mp3",
        utterance_text="bật đèn",
        test_type="device_control",
        expected_result="Đèn được bật.",
    )

    client.run_case(run_dir, case)

    assert events.index("mic_prepared_start=True") < events.index("mic_stop")
    assert events.index("mic_stop") < events.index("playback_started")
    assert events.index("playback_started") < events.index("mic_start")
    assert events.index("mic_start") < events.index("response_recorded")
    assert events.index("response_recorded") < events.index("playback_wait_finished")
    assert events.index("response_recorded") < len(events) - 2
    assert events[-2:] == ["mic_stop", "mic_close"]
