"""Local Vietnamese goodbye recognition on reply-only audio."""
from functools import lru_cache
import re
import unicodedata


@lru_cache(maxsize=2)
def load_model(model_name='small'):
    from faster_whisper import WhisperModel
    return WhisperModel(model_name, device='cpu', compute_type='int8')


def contains_goodbye(text):
    normalized = ''.join(c for c in unicodedata.normalize('NFD', text.lower())
                         if unicodedata.category(c) != 'Mn')
    words = re.findall(r'\w+', normalized)
    return any(words[i:i+2] == ['tam', 'biet'] for i in range(len(words)-1))


def recognize_goodbye(path, model_name='small'):
    segments, _ = load_model(model_name).transcribe(str(path), language='vi', beam_size=5,
        vad_filter=True, condition_on_previous_text=False, temperature=0.)
    text = ' '.join(segment.text.strip() for segment in segments
                    if segment.no_speech_prob < .6 and segment.avg_logprob > -1.)
    return dict(detected=contains_goodbye(text), transcript=text, recognizer='faster_whisper_local', model=model_name)
