from __future__ import annotations

import base64
import json
import shutil
import subprocess
import threading
import time
import wave
from array import array
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from .audio_utils import ensure_demo_wav
from .e2e_models import E2EPlaybackResult, E2ETestCase


class E2ESpeakerClient(Protocol):
    def run_case(self, run_dir: Path, case: E2ETestCase) -> E2EPlaybackResult:
        ...


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


class MockE2ESpeakerClient:
    def __init__(self, response_audio_dir_name: str = "response_audio") -> None:
        self.response_audio_dir_name = response_audio_dir_name

    def run_case(self, run_dir: Path, case: E2ETestCase) -> E2EPlaybackResult:
        started = _now_iso()
        started_perf = time.perf_counter()

        base_dir = run_dir.parents[2]
        input_path = base_dir / case.audio_file
        ensure_demo_wav(input_path, frequency_hz=440)

        response_dir = run_dir / self.response_audio_dir_name
        response_dir.mkdir(parents=True, exist_ok=True)
        response_audio_path = response_dir / f"{case.test_case_id}_response.wav"
        ensure_demo_wav(response_audio_path, frequency_hz=660, duration_seconds=0.65)

        time.sleep(0.02)
        response_started = _now_iso()
        latency_ms = int((time.perf_counter() - started_perf) * 1000) + 900

        response_text = self._mock_response_text(case)
        response_audio_path.with_suffix(".json").write_text(
            json.dumps(
                {
                    "test_case_id": case.test_case_id,
                    "response_transcript": response_text,
                    "note": "Mock transcript sidecar. Với loa thật, thay bằng STT hoặc Gemini Audio Understanding.",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        actual_device_state = case.expected_device_state if case.test_type in ("device_control", "scene_activation") else {}
        return E2EPlaybackResult(
            playback_started_at=started,
            response_started_at=response_started,
            latency_ms=latency_ms,
            response_audio_path=str(response_audio_path),
            response_text=response_text,
            actual_result="Mock speaker completed case.",
            actual_device_state=actual_device_state,
            raw={"provider": "mock", "input_audio_path": str(input_path)},
        )

    @staticmethod
    def _mock_response_text(case: E2ETestCase) -> str:
        if case.test_type == "content_question":
            if case.required_answer_points:
                return " ".join(case.required_answer_points)
            return case.expected_result
        if "âm lượng" in case.utterance_text.lower():
            return "Đã chỉnh âm lượng."
        return "Đã thực hiện."


class HttpE2ESpeakerClient:
    def __init__(self, endpoint: str, timeout_seconds: int = 30) -> None:
        self.endpoint = endpoint
        self.timeout_seconds = timeout_seconds

    def run_case(self, run_dir: Path, case: E2ETestCase) -> E2EPlaybackResult:
        try:
            import requests
        except ImportError as exc:
            raise RuntimeError("Install requests package to use speaker.protocol=http") from exc

        started = _now_iso()
        started_perf = time.perf_counter()
        base_dir = run_dir.parents[2]
        input_audio_path = base_dir / case.audio_file
        if not input_audio_path.exists():
            raise FileNotFoundError(f"Input audio not found: {input_audio_path}")

        payload = {
            "test_case_id": case.test_case_id,
            "audio_path": str(input_audio_path),
            "utterance_text": case.utterance_text,
            "test_type": case.test_type,
            "expected_result": case.expected_result,
            "expected_device_state": case.expected_device_state,
            "required_answer_points": case.required_answer_points,
        }
        response = requests.post(self.endpoint, json=payload, timeout=self.timeout_seconds)
        response.raise_for_status()
        data = response.json()
        response_started = data.get("response_started_at") or _now_iso()

        response_audio_path = data.get("response_audio_path")
        if data.get("response_audio_base64"):
            response_dir = run_dir / "response_audio"
            response_dir.mkdir(parents=True, exist_ok=True)
            response_audio_path = str(response_dir / f"{case.test_case_id}_response.wav")
            Path(response_audio_path).write_bytes(base64.b64decode(data["response_audio_base64"]))

        return E2EPlaybackResult(
            playback_started_at=started,
            response_started_at=response_started,
            latency_ms=data.get("latency_ms") or int((time.perf_counter() - started_perf) * 1000),
            response_audio_path=response_audio_path,
            response_text=data.get("response_text", ""),
            actual_result=data.get("actual_result", ""),
            actual_device_state=data.get("actual_device_state", {}),
            raw=data,
        )


class LocalPlaybackE2ESpeakerClient:
    """Play input audio through the computer's default speaker instead of sending it by IP."""

    def __init__(
        self,
        playback_command: str | None = None,
        output_device_name: str | None = None,
        response_audio_mode: str = "existing_file",
        response_audio_template: str = "data/manual_response_audio/{test_case_id}_response.wav",
        microphone_device: str | int | None = None,
        microphone_sample_rate: int = 16000,
        microphone_channels: int = 1,
        microphone_speech_threshold: int = 500,
        microphone_capture_during_playback: bool = False,
        microphone_preroll_seconds: float = 2.0,
        microphone_start_after_playback_seconds: float = 1.5,
        microphone_start_timeout_seconds: float = 8.0,
        microphone_max_record_seconds: float = 20.0,
        microphone_silence_stop_seconds: float = 2.0,
        timeout_seconds: int = 30,
    ) -> None:
        self.playback_command = playback_command
        self.output_device_name = output_device_name
        self.response_audio_mode = response_audio_mode
        self.response_audio_template = response_audio_template
        self.microphone_device = microphone_device
        self.microphone_sample_rate = microphone_sample_rate
        self.microphone_channels = microphone_channels
        self.microphone_speech_threshold = microphone_speech_threshold
        self.microphone_capture_during_playback = microphone_capture_during_playback
        self.microphone_preroll_seconds = microphone_preroll_seconds
        self.microphone_start_after_playback_seconds = microphone_start_after_playback_seconds
        self.microphone_start_timeout_seconds = microphone_start_timeout_seconds
        self.microphone_max_record_seconds = microphone_max_record_seconds
        self.microphone_silence_stop_seconds = microphone_silence_stop_seconds
        self.timeout_seconds = timeout_seconds
        self._output_device_selected = False
        self._resolved_input_device: tuple[Any, str] | None = None

    def run_case(self, run_dir: Path, case: E2ETestCase) -> E2EPlaybackResult:
        base_dir = run_dir.parents[2]
        input_audio_path = base_dir / case.audio_file
        if not input_audio_path.exists():
            raise FileNotFoundError(f"Input audio not found: {input_audio_path}")

        started = _now_iso()
        started_perf = time.perf_counter()

        # Chọn loa phát JBL
        self._select_output_device()

        microphone_stream = None
        playback_process = None
        response_audio_path = None
        try:
            effective_threshold = self.microphone_speech_threshold
            if self.response_audio_mode == "microphone":
                input_device_id, input_device_name = self._resolve_input_device()
                # Đo noise floor trước khi phát lệnh, sau đó tắt mic trong suốt playback.
                microphone_stream = self._open_microphone_stream(device=input_device_id, start=True)
                ambient_rms = self._calibrate_noise(microphone_stream)
                effective_threshold = max(
                    self.microphone_speech_threshold,
                    int(ambient_rms * 1.8) + 60,
                )
                microphone_stream.stop()
                print(
                    f"  [Micro] Đã chuẩn bị mic (đang OFF): {input_device_name}; "
                    f"noise RMS={ambient_rms}, threshold={effective_threshold}"
                )

            # Bắt đầu phát câu lệnh, sau đó bật mic sớm khi audio vẫn đang phát.
            print(f"  [Loa JBL] Bắt đầu phát câu lệnh: {input_audio_path.name}")
            command_started_perf = time.perf_counter()
            playback_process = self._start_playback_async(input_audio_path)
            microphone_delay = self.microphone_start_after_playback_seconds
            deadline = command_started_perf + microphone_delay
            while time.perf_counter() < deadline:
                if playback_process is not None and playback_process.poll() is not None:
                    break
                time.sleep(0.01)

            # Bật mic sau khoảng delay cấu hình, kể cả khi audio vẫn đang phát.
            if self.response_audio_mode == "microphone":
                microphone_start_requested_perf = time.perf_counter()
                microphone_stream.start()
                microphone_started_perf = time.perf_counter()
                mic_start_delay_ms = round(
                    (microphone_started_perf - command_started_perf) * 1000,
                    2,
                )
                print("  [Micro] Đã bật mic trong lúc audio lệnh đang phát; đang chờ phản hồi...")
                print(f"  [Timing] Bắt đầu phát -> mic ON: {mic_start_delay_ms} ms")
                response_audio_path = self._record_microphone_response_live(
                    run_dir=run_dir,
                    case=case,
                    stream=microphone_stream,
                    playback_process=playback_process,
                    effective_threshold=effective_threshold,
                )

            if playback_process is not None:
                playback_process.wait(timeout=self.timeout_seconds)
                if playback_process.returncode != 0:
                    raise RuntimeError(f"Lệnh phát audio kết thúc với mã lỗi {playback_process.returncode}.")
            playback_finished_perf = time.perf_counter()
            response_started = _now_iso()
        finally:
            if playback_process is not None and playback_process.poll() is None:
                try:
                    playback_process.terminate()
                except Exception:
                    pass
            if microphone_stream is not None:
                try:
                    microphone_stream.stop()
                    microphone_stream.close()
                    print("  [Micro] Đã tắt mic; sẵn sàng phát testcase tiếp theo.")
                except Exception:
                    pass

        if response_audio_path is None:
            return E2EPlaybackResult(
                playback_started_at=started,
                response_started_at=None,
                latency_ms=None,
                response_audio_path=None,
                response_text="",
                actual_result="",
                raw={
                    "provider": "local_playback",
                    "input_audio_path": str(input_audio_path),
                    "response_audio_mode": self.response_audio_mode,
                    "playback_duration_ms": int((playback_finished_perf - started_perf) * 1000),
                },
                error="Response capture is not configured or failed to capture response audio.",
            )

        latency_ms = int((playback_finished_perf - started_perf) * 1000)
        return E2EPlaybackResult(
            playback_started_at=started,
            response_started_at=response_started,
            latency_ms=latency_ms,
            response_audio_path=str(response_audio_path),
            response_text="",
            actual_result="Local playback completed; response audio supplied from configured source.",
            actual_device_state={},
            raw={
                "provider": "local_playback",
                "input_audio_path": str(input_audio_path),
                "response_audio_mode": self.response_audio_mode,
                "command_started_perf": command_started_perf,
                "command_finished_perf": playback_finished_perf,
                "microphone_start_requested_perf": microphone_start_requested_perf,
                "microphone_started_perf": microphone_started_perf,
                "mic_start_delay_ms": mic_start_delay_ms,
            },
        )

    def _start_playback_async(self, input_audio_path: Path) -> subprocess.Popen | None:
        if self.playback_command:
            command = self.playback_command.format(audio_path=str(input_audio_path))
            return subprocess.Popen(command, shell=True)

        if input_audio_path.suffix.lower() != ".wav":
            raise RuntimeError(
                "Default local playback currently supports .wav only. "
                "Set speaker.playback_command for mp3 or other formats."
            )

        try:
            import winsound
            winsound.PlaySound(str(input_audio_path), winsound.SND_FILENAME | winsound.SND_ASYNC)
            return None
        except ImportError as exc:
            raise RuntimeError(
                "Default local playback without playback_command is only supported on Windows WAV files."
            ) from exc

    def _select_output_device(self) -> None:
        if self._output_device_selected:
            return
        target = self.output_device_name or "JBL 1"
        switch_audio_source = shutil.which("SwitchAudioSource")
        fallback_path = Path("/opt/homebrew/bin/SwitchAudioSource")
        if not switch_audio_source and fallback_path.exists():
            switch_audio_source = str(fallback_path)
        if not switch_audio_source:
            raise RuntimeError(
                "Không tìm thấy SwitchAudioSource; không thể đảm bảo audio phát qua JBL. "
                "Cài bằng: brew install switchaudio-osx"
            )

        subprocess.run(
            [switch_audio_source, "-s", target, "-t", "output"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        current = subprocess.run(
            [switch_audio_source, "-c", "-t", "output"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        if current.casefold() != target.casefold():
            raise RuntimeError(
                f"Chọn output thất bại: yêu cầu {target!r}, output hiện tại là {current!r}."
            )
        # Cho CoreAudio/Bluetooth ổn định route trước khi gọi afplay.
        time.sleep(0.5)
        print(f"  [Output] Đã xác minh loa phát hiện tại: {current}")
        self._output_device_selected = True

    def _resolve_input_device(self) -> tuple[Any, str]:
        if self._resolved_input_device is not None:
            return self._resolved_input_device
        target_name = str(self.microphone_device or "MacBook Air Microphone")
        switch_audio_source = shutil.which("SwitchAudioSource") or "/opt/homebrew/bin/SwitchAudioSource"
        if switch_audio_source:
            try:
                subprocess.run(
                    [switch_audio_source, "-s", target_name, "-t", "input"],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
            except Exception:
                pass

        try:
            import sounddevice as sd
            devices = sd.query_devices()
            # Tìm device khớp với target_name
            for idx, dev in enumerate(devices):
                if dev.get("max_input_channels", 0) > 0 and target_name.lower() in dev.get("name", "").lower():
                    self._resolved_input_device = (idx, dev["name"])
                    return self._resolved_input_device
            # Fallback sang device có tên MacBook
            for idx, dev in enumerate(devices):
                if dev.get("max_input_channels", 0) > 0 and "macbook" in dev.get("name", "").lower():
                    self._resolved_input_device = (idx, dev["name"])
                    return self._resolved_input_device
            default_in = sd.default.device[0]
            self._resolved_input_device = (default_in, devices[default_in]["name"])
            return self._resolved_input_device
        except Exception:
            self._resolved_input_device = (None, target_name)
            return self._resolved_input_device

    def _open_microphone_stream(self, device: Any = None, start: bool = True) -> Any:
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise RuntimeError(
                "Install sounddevice to use response_audio.mode=microphone: pip install sounddevice"
            ) from exc

        stream = sd.RawInputStream(
            samplerate=self.microphone_sample_rate,
            blocksize=max(1, int(self.microphone_sample_rate * 0.05)),
            device=device,
            channels=self.microphone_channels,
            dtype="int16",
        )
        if start:
            try:
                stream.start()
            except BaseException:
                stream.close()
                raise
        return stream

    def _calibrate_noise(self, stream: Any) -> int:
        samples_list: list[int] = []
        chunk_size = max(1, int(self.microphone_sample_rate * 0.05))
        for _ in range(4):
            try:
                data, _ = stream.read(chunk_size)
                samples_list.append(_pcm16_rms(bytes(data)))
            except Exception:
                break
        if not samples_list:
            return 140
        return int(sum(samples_list) / len(samples_list))

    def _record_microphone_response_live(
        self,
        run_dir: Path,
        case: E2ETestCase,
        stream: Any,
        playback_process: subprocess.Popen | None,
        effective_threshold: int,
    ) -> Path:
        response_dir = run_dir / "response_audio"
        response_dir.mkdir(parents=True, exist_ok=True)
        response_audio_path = response_dir / f"{case.test_case_id}_response.wav"

        chunk_size = max(1, int(self.microphone_sample_rate * 0.05))
        chunk_duration = chunk_size / self.microphone_sample_rate

        frames_all: list[tuple[float, bytes]] = []
        speech_started = False
        silence_seconds = 0.0
        start_time = time.perf_counter()
        playback_ended_time: float | None = None
        assistant_speaking_time: float | None = None

        print(f"  [Micro] Đang lắng nghe phản hồi sau playback (ngưỡng RMS >= {effective_threshold})...")

        while time.perf_counter() - start_time < self.microphone_max_record_seconds:
            data, _overflowed = stream.read(chunk_size)
            chunk = bytes(data)
            now = time.perf_counter()
            rms = _pcm16_rms(chunk)
            actual_chunk_duration = len(chunk) / (
                2 * self.microphone_channels * self.microphone_sample_rate
            )
            frames_all.append((now, chunk))

            # Kiểm tra tiến trình phát loa JBL
            if playback_process is not None:
                if playback_process.poll() is not None and playback_ended_time is None:
                    playback_ended_time = now
                    print(f"  [Loa JBL] Câu lệnh đã phát xong ({playback_ended_time - start_time:.1f}s). Chờ loa trợ lý phản hồi...")

            is_playing = playback_process is not None and playback_process.poll() is None

            # CHỈ nhận diện giọng nói của loa trợ lý ảo SAU KHI câu lệnh JBL đã phát xong hoàn toàn!
            if not is_playing:
                if rms >= effective_threshold:
                    if not speech_started:
                        speech_started = True
                        assistant_speaking_time = now
                        print(f"  [Micro] >>> ĐÃ PHÁT HIỆN LOA TRỢ LÝ ẢO NÓI (RMS={rms})! Đang thu âm...")
                    silence_seconds = 0.0
                elif speech_started:
                    silence_seconds += actual_chunk_duration
                    if silence_seconds >= self.microphone_silence_stop_seconds:
                        print(f"  [Micro] Loa trợ lý ảo đã nói xong (im lặng {silence_seconds:.1f}s). Hoàn tất thu âm!")
                        break

            # Kiểm tra timeout nếu câu lệnh dứt mà quá start_timeout_seconds không có phản hồi
            ref_time = playback_ended_time or start_time
            if not is_playing and not speech_started and (now - ref_time) >= self.microphone_start_timeout_seconds:
                raise RuntimeError(
                    f"Microphone không phát hiện âm thanh phản hồi sau {self.microphone_start_timeout_seconds:.0f}s kể từ khi phát xong câu lệnh. "
                    f"(Ngưỡng RMS={effective_threshold})."
                )

        if not speech_started:
            raise RuntimeError(
                "Microphone không ghi nhận được phản hồi từ loa trợ lý ảo. "
                f"threshold={effective_threshold}, timeout={self.microphone_start_timeout_seconds}s."
            )

        # Cắt chính xác từ lúc trước khi trợ lý bắt đầu nói 0.3s (đảm bảo không mất từ đầu và không dính câu lệnh JBL)
        audio_start = (assistant_speaking_time - 0.3) if assistant_speaking_time else start_time
        if playback_ended_time is not None:
            audio_start = max(audio_start, playback_ended_time)
        selected_frames = [f for t, f in frames_all if t >= audio_start]
        if not selected_frames:
            selected_frames = [f for _, f in frames_all]

        with wave.open(str(response_audio_path), "wb") as wav_file:
            wav_file.setnchannels(self.microphone_channels)
            wav_file.setsampwidth(2)
            wav_file.setframerate(self.microphone_sample_rate)
            wav_file.writeframes(b"".join(selected_frames))

        total_audio_sec = len(b"".join(selected_frames)) / (self.microphone_sample_rate * 2 * self.microphone_channels)
        print(f"  [Micro] Đã lưu file phản hồi: {response_audio_path.name} (độ dài: {total_audio_sec:.1f}s)")
        return response_audio_path

    def _record_microphone_response(self, run_dir: Path, case: E2ETestCase, stream: Any) -> Path:
        """Backward-compatible synchronous microphone recorder used by tests/tools."""
        return self._record_microphone_response_live(
            run_dir=run_dir,
            case=case,
            stream=stream,
            playback_process=None,
            effective_threshold=self.microphone_speech_threshold,
        )


def build_e2e_speaker_client(config: dict[str, Any]) -> E2ESpeakerClient:
    protocol = config.get("protocol") or config.get("provider", "mock")
    if protocol == "mock":
        return MockE2ESpeakerClient()
    if protocol == "local_playback":
        response_audio = config.get("response_audio", {})
        microphone = response_audio.get("microphone", {})
        return LocalPlaybackE2ESpeakerClient(
            playback_command=config.get("playback_command") or None,
            output_device_name=config.get("output_device_name") or None,
            response_audio_mode=response_audio.get("mode", "existing_file"),
            response_audio_template=response_audio.get(
                "template",
                "data/manual_response_audio/{test_case_id}_response.wav",
            ),
            microphone_device=microphone.get("device"),
            microphone_sample_rate=int(microphone.get("sample_rate", 16000)),
            microphone_channels=int(microphone.get("channels", 1)),
            microphone_speech_threshold=int(microphone.get("speech_threshold", 500)),
            microphone_capture_during_playback=bool(microphone.get("capture_during_playback", False)),
            microphone_preroll_seconds=float(microphone.get("preroll_seconds", 2.0)),
            microphone_start_after_playback_seconds=float(
                microphone.get("start_after_playback_seconds", 1.5)
            ),
            microphone_start_timeout_seconds=float(microphone.get("start_timeout_seconds", 8.0)),
            microphone_max_record_seconds=float(microphone.get("max_record_seconds", 20.0)),
            microphone_silence_stop_seconds=float(microphone.get("silence_stop_seconds", 2.0)),
            timeout_seconds=int(config.get("timeout_seconds", 30)),
        )
    if protocol == "http":
        endpoint = config.get("endpoint")
        if not endpoint:
            raise ValueError("speaker.endpoint is required when speaker.protocol=http")
        return HttpE2ESpeakerClient(endpoint=endpoint, timeout_seconds=int(config.get("timeout_seconds", 30)))
    raise ValueError(f"Unsupported speaker protocol: {protocol}")


def _pcm16_rms(chunk: bytes) -> int:
    samples = array("h")
    samples.frombytes(chunk)
    if not samples:
        return 0
    return int((sum(sample * sample for sample in samples) / len(samples)) ** 0.5)

