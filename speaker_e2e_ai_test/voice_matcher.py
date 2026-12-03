"""Local time/frequency template matching; no cloud or speech transcription."""
import subprocess
from pathlib import Path

import numpy as np

RATE = 16000
HOP = 160


def decode(path):
    result = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 's16le',
                             '-ar', str(RATE), '-ac', '1', '-'],
                            check=True, capture_output=True, timeout=30)
    return np.frombuffer(result.stdout, dtype='<i2').astype(np.float32)


def features(samples):
    if len(samples) < 400:
        return np.empty((0, 32), dtype=np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(samples, 400)[::HOP]
    power = abs(np.fft.rfft(frames * np.hanning(400), n=512)) ** 2
    edges = np.unique(np.geomspace(3, 250, 33).astype(int))
    # Fixed log-frequency bands, with frame loudness removed.
    bands = np.stack([power[:, a:b].mean(axis=1) for a, b in zip(edges, edges[1:])], axis=1)
    values = np.log1p(bands)
    return values - values.mean(axis=1, keepdims=True)


class VoiceMatcher:
    def __init__(self, reference, threshold=.65, min_rms=150):
        if not 0 < threshold <= 1:
            raise ValueError('voice match threshold phải trong (0, 1].')
        self.reference = str(Path(reference).resolve())
        samples = decode(reference)
        active = np.flatnonzero(abs(samples) > max(150, abs(samples).max(initial=0)*.06))
        if not len(active):
            raise ValueError('voice_test không có tín hiệu đủ lớn.')
        start = max(0, active[0]-800)
        end = min(len(samples), active[-1]+801)
        self.samples = samples[start:end]
        if len(self.samples) < 3200:
            raise ValueError('Âm mẫu voice_test phải dài ít nhất 0.2 giây.')
        self.templates = []
        for speed in (.9, 1., 1.1):
            stretched = np.interp(np.arange(0, len(self.samples), speed), np.arange(len(self.samples)), self.samples)
            template = features(stretched)
            template -= template.mean(axis=0, keepdims=True)
            norm = np.linalg.norm(template)
            if norm > 1e-6:
                self.templates.append((template, norm))
        if not self.templates:
            raise ValueError('Âm mẫu không có đặc trưng biến thiên để đối chiếu.')
        self.threshold, self.min_rms = threshold, min_rms

    def check(self, pcm, sample_rate=RATE, channels=1):
        samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32)
        samples = samples.reshape(-1, channels).mean(axis=1)
        if sample_rate != RATE and len(samples):
            samples = np.interp(np.arange(0, len(samples), sample_rate/RATE), np.arange(len(samples)), samples)
        observed = features(samples)
        best, onset = 0., None
        for template, norm in self.templates:
            length = len(template)
            for index in range(0, max(0, len(observed)-length+1), 2):
                segment = observed[index:index+length]
                centered = segment - segment.mean(axis=0, keepdims=True)
                denominator = np.linalg.norm(centered)*norm
                score = float(np.sum(centered*template)/denominator) if denominator > 1e-6 else 0.
                audio = samples[index*HOP:(index+length)*HOP]
                rms = float(np.sqrt(np.mean(audio**2))) if len(audio) else 0
                if rms >= self.min_rms and score > best:
                    best, onset = score, index*HOP/RATE
        return dict(detected=best >= self.threshold, score=round(best, 4), threshold=self.threshold,
                    onset_seconds=onset if best >= self.threshold else None,
                    reference=self.reference, detector='spectral_template_v1')
