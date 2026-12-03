"""Content-independent response detector for audio after stimulus playback."""
import numpy as np


class SoundResponseMatcher:
    reference = ''

    def __init__(self, threshold=500, min_active_seconds=.2):
        self.threshold = float(threshold)
        self.min_active_seconds = float(min_active_seconds)
        if not np.isfinite(self.threshold) or self.threshold <= 0 or not np.isfinite(self.min_active_seconds) or self.min_active_seconds <= 0:
            raise ValueError('Ngưỡng và thời lượng âm thanh phải >0, hữu hạn.')

    def check(self, pcm, sample_rate=16000, channels=1, require_silence=True):
        samples = np.frombuffer(pcm, dtype='<i2').astype(np.float64).reshape(-1, channels)
        step = max(1, int(sample_rate*.02))
        run = quiet = gap = 0.
        onset = first = None
        levels = [float(np.sqrt(np.mean(samples[i:i+step]**2))) for i in range(0,len(samples),step)]
        # Quiet frames estimate the local floor; keep the configured threshold as a ceiling.
        floor = float(np.percentile(levels, 20)) if levels else 0.
        effective_threshold = max(floor*1.35, min(self.threshold, max(150., floor*1.6+30.)))
        for index, rms in enumerate(levels):
            start = index*step
            duration = len(samples[start:start+step])/sample_rate
            if rms >= effective_threshold:
                if onset is None:
                    onset = start/sample_rate
                run += duration
                gap = quiet = 0.
                if first is None and run+1e-9 >= self.min_active_seconds:
                    first = onset
            else:
                quiet += duration
                gap += duration
                # Speech has short inter-syllable gaps; count active time, not gaps.
                if gap > .1:
                    onset = None
                    run = 0.
        detected = first is not None and (not require_silence or quiet+.00001 >= .4)
        return dict(detected=detected, onset_seconds=first if detected else None, score=None,
                    threshold=effective_threshold, noise_floor_rms=floor, configured_threshold=self.threshold, min_active_seconds=self.min_active_seconds,
                    detector='local_response_energy_v2')
