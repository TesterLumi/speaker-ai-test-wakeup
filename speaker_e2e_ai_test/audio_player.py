"""Play a complete PCM WAV through an explicitly selected output device."""
from __future__ import annotations

import argparse
import wave


def play(path, device_name, warmup_seconds=1.5):
    import sounddevice as sd

    matches = [i for i, device in enumerate(sd.query_devices())
               if device['max_output_channels'] > 0
               and device['name'].casefold() == device_name.casefold()]
    if len(matches) != 1:
        raise RuntimeError(f'Không xác định duy nhất loa phát: {device_name!r}')
    with wave.open(str(path), 'rb') as audio:
        if audio.getsampwidth() != 2 or audio.getcomptype() != 'NONE':
            raise ValueError('Playback yêu cầu WAV PCM 16-bit.')
        rate, channels = audio.getframerate(), audio.getnchannels()
        frame_bytes = channels * 2
        # Load everything before opening the stream. A single blocking write lets
        # PortAudio feed its buffers without Python/disk work between 50 ms chunks.
        expected_frames = audio.getnframes()
        payload = audio.readframes(expected_frames)
        if len(payload) != expected_frames * frame_bytes:
            raise RuntimeError('Không đọc đủ số mẫu audio nguồn.')
        queued = bytes(int(rate * warmup_seconds) * frame_bytes) + payload
        written = 0
        with sd.RawOutputStream(device=matches[0], samplerate=rate, channels=channels,
                                dtype='int16', latency='high', blocksize=0) as stream:
            if stream.write(queued):
                raise RuntimeError('Output underflow: audio có thể bị mất mẫu, không chấm lượt này.')
            written = expected_frames
            # stop() drains queued samples rather than aborting the final syllable.
            stream.stop()
        print(f'  [PLAY DONE] Đã gửi đủ {written}/{audio.getnframes()} mẫu PCM tới {device_name}', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--audio', required=True)
    parser.add_argument('--device', required=True)
    parser.add_argument('--warmup-seconds', type=float, default=1.5)
    args = parser.parse_args()
    if args.warmup_seconds < 0:
        parser.error('--warmup-seconds phải >= 0')
    play(args.audio, args.device, warmup_seconds=args.warmup_seconds)


if __name__ == '__main__':
    main()
