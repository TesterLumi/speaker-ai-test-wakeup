from types import SimpleNamespace

import numpy as np
import pytest

from speaker_e2e_ai_test import wakeup_recognizer as module


@pytest.mark.parametrize('text', [
    'Dạ em nghe rồi, anh chị cần em hỗ trợ gì ạ?',
    'Có em', 'Em đây ạ', 'Anh chị cần em hỗ trợ điều gì ạ?',
    'Dạ em ơi rồi, em chỉ cần em hỗ trợ điều gì ạ.',
    'Dạ em nghe rồi. Tạm biệt!',
])
def test_acknowledgement_variants(text):
    assert module.is_acknowledgement(text)


@pytest.mark.parametrize('text', ['Tạm biệt', 'Cảm ơn mọi người', 'OK Lumi', '', 'Hôm nay trời có mưa'])
def test_other_speech_not_acknowledgement(text):
    assert not module.is_acknowledgement(text)


def test_goodbye_after_acknowledgement_keeps_pass_and_first_onset(monkeypatch):
    segments = [SimpleNamespace(text=text, start=start, no_speech_prob=.2, avg_logprob=-.3)
                for start, text in [(.18, 'Dạ em nghe rồi, anh chị cần em hỗ trợ gì ạ'), (5., 'Tạm biệt')]]
    class Model:
        def transcribe(self, *args, **kwargs): return iter(segments), None
    monkeypatch.setattr(module, 'load_model', lambda _: Model())
    result = module.WakeupRecognizer().check(np.zeros(160000, dtype='<i2').tobytes())
    assert result['detected'] and result['onset_seconds'] == .18
    assert 'Tạm biệt' in result['transcript']


def test_context_keeps_input_for_asr_but_excludes_its_words_from_pass(monkeypatch):
    segments = [SimpleNamespace(text=text, start=start, no_speech_prob=.2, avg_logprob=-.3)
                for start, text in [(1., 'Có em'), (3.89, 'OK Lumi'),
                                    (5.89, 'Dạ em nghe rồi, anh chị cần em hỗ trợ gì ạ')]]
    class Model:
        def transcribe(self, samples, **kwargs):
            assert len(samples) == 16000*12  # Full recording, not a cropped tail.
            return iter(segments), None
    monkeypatch.setattr(module, 'load_model', lambda _: Model())
    recognizer = module.WakeupRecognizer()
    result = recognizer.check(np.zeros(16000*12, dtype='<i2').tobytes(), start_after_seconds=4.45)
    assert result['detected'] and result['onset_seconds'] == pytest.approx(1.44)
    result = recognizer.check(np.zeros(16000*12, dtype='<i2').tobytes(), start_after_seconds=6.)
    assert not result['detected']
