"""Local semantic fallback for assistant wakeup acknowledgements."""
import re
import unicodedata

from .goodbye_recognizer import load_model


def is_acknowledgement(text):
    text = ''.join(c for c in unicodedata.normalize('NFD', text.lower())
                   if unicodedata.category(c) != 'Mn').replace('đ', 'd')
    text = ' '.join(re.findall(r'\w+', text))
    phrases = ('em nghe', 'em day', 'co em', 'em ho tro', 'can ho tro', 'giup gi',
               'toi co the giup', 'toi co the ho tro')
    padded = ' '+text+' '
    return any(' '+phrase+' ' in padded for phrase in phrases)


class WakeupRecognizer:
    def __init__(self, model_name='small'):
        self.model = load_model(model_name)

    def check(self, pcm, sample_rate=16000, channels=1, start_after_seconds=0.):
        import numpy as np
        samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32).reshape(-1, channels).mean(axis=1)/32768
        if sample_rate != 16000:
            samples = np.interp(np.arange(0, len(samples), sample_rate/16000), np.arange(len(samples)), samples).astype(np.float32)
        segments, _ = self.model.transcribe(samples, language='vi', beam_size=3, vad_filter=True,
                                             condition_on_previous_text=False, temperature=0.)
        transcript, onset = [], None
        for segment in segments:
            if segment.no_speech_prob >= .6 or segment.avg_logprob <= -1.:
                continue
            transcript.append(segment.text.strip())
            if (onset is None and segment.start >= start_after_seconds
                    and is_acknowledgement(segment.text)):
                onset = segment.start - start_after_seconds
        return dict(detected=onset is not None, onset_seconds=onset, transcript=' '.join(transcript),
                    detector='local_acknowledgement_asr_context_v2', score=None)
