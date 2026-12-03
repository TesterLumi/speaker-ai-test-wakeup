"""Offline PCM energy detector; no speech recognition or external API."""
from __future__ import annotations

import argparse
import json
import math
import wave
from array import array


def check_recording(path, threshold=500, min_active_seconds=.2):
    if not math.isfinite(threshold) or threshold <= 0 or not math.isfinite(min_active_seconds) or min_active_seconds <= 0:
        raise ValueError('Ngưỡng và thời gian âm thanh tối thiểu phải > 0, hữu hạn.')
    active = longest = current = 0.
    first = None
    run_start = None
    peak = 0
    with wave.open(str(path), 'rb') as audio:
        if audio.getsampwidth() != 2 or audio.getcomptype() != 'NONE':
            raise ValueError('Bản thu phải là WAV PCM 16-bit.')
        rate, channels = audio.getframerate(), audio.getnchannels()
        position = 0.
        while True:
            chunk = audio.readframes(max(1, int(rate * .02)))
            if not chunk:
                break
            samples = array('h', chunk)
            rms = math.sqrt(sum(x*x for x in samples) / len(samples))
            duration = len(samples) / (rate * channels)
            peak = max(peak, int(rms))
            if rms >= threshold:
                active += duration
                current += duration
                if run_start is None:
                    run_start = position
                if first is None and current + 1e-9 >= min_active_seconds:
                    first = run_start
                longest = max(longest, current)
            else:
                current = 0.
                run_start = None
            position += duration
    detected = longest + 1e-9 >= min_active_seconds
    return dict(status='PASS' if detected else 'FAIL', detected=detected,
                first_active_seconds=first if detected else None, active_seconds=round(active, 4),
                longest_active_seconds=round(longest, 4), peak_rms=peak,
                threshold=threshold, min_active_seconds=min_active_seconds,
                detector='local_pcm_energy_v1')


def main():
    parser = argparse.ArgumentParser(description='Kiểm tra bản thu có âm thanh, không dùng Gemini.')
    parser.add_argument('audio')
    parser.add_argument('--threshold', type=float, default=500)
    parser.add_argument('--min-active-seconds', type=float, default=.2)
    args = parser.parse_args()
    print(json.dumps(check_recording(args.audio, args.threshold, args.min_active_seconds), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
