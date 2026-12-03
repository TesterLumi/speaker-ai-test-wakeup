import wave

import pytest

from speaker_e2e_ai_test.local_audio_check import check_recording
from speaker_e2e_ai_test import wakeup_runner as runner


def wav(path, samples):
    from array import array
    with wave.open(str(path), 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(array('h', samples).tobytes())


@pytest.mark.parametrize('level,seconds,expected', [(0, 1, 'FAIL'), (50, 1, 'FAIL'),
    (1000, .04, 'FAIL'), (1000, .3, 'PASS')])
def test_energy_and_duration(tmp_path, level, seconds, expected):
    p = tmp_path / 'response.wav'
    wav(p, [level] * int(seconds * 16000))
    assert check_recording(p)['status'] == expected


def test_input_question_does_not_count_and_no_api_is_used(tmp_path):
    response = tmp_path / '001.wav'
    weather = tmp_path / '001_weather.wav'
    wav(weather, [2000] * 16000 + [0] * 16000)
    class ForbiddenAPI:
        def _call_gemini_audio(self, *args):
            raise AssertionError('No API call allowed')
    result = runner.evaluate_weather_recordings(ForbiddenAPI(), 'wake.wav', response, 1,
                                                'weather.mp3', weather, 1, 8, 20)
    assert result['status'] == 'FAIL'
    wav(weather, [2000] * 16000 + [1500] * 16000)
    result = runner.evaluate_weather_recordings(ForbiddenAPI(), 'wake.wav', response, 1,
                                                'weather.mp3', weather, 1, 8, 20)
    assert result['status'] == 'PASS'
    assert result['transcript'] == ''


@pytest.mark.parametrize('question_level,bye_level,expected,phase', [
    (0, 1500, 'FAIL', 'none'), (1500, 0, 'PASS', 'weather'),
    (0, 0, 'FAIL', 'none'), (1500, 1500, 'PASS', 'weather')])
def test_question_or_goodbye_reply_counts_but_not_input(tmp_path, monkeypatch, question_level, bye_level, expected, phase):
    response = tmp_path / '001.wav'
    weather = tmp_path / '001_weather.wav'
    bye = tmp_path / '001_goodbye.wav'
    # Both source commands are loud; only post-playback samples may count.
    wav(weather, [2500] * 16000 + [question_level] * 16000)
    wav(bye, [2500] * 16000 + [bye_level] * 16000)
    runner.atomic_json(bye.with_suffix('.capture.json'), {'playback_seconds': 1})
    result = runner.evaluate_weather_recordings({}, 'wake.wav', response, 1,
                                                'weather.mp3', weather, 1, 8, 20)
    assert result['status'] == expected
    assert result['response_phase'] == phase
    assert result['goodbye_status'] == 'NOT_EVALUATED'
    assert not (tmp_path / '001_goodbye_reply.wav').exists()


@pytest.mark.parametrize('text,expected', [('Tạm biệt bạn nhé!', True), ('tam biet', True),
    ('Em đây', False), ('Tạm thời chưa biết', False), ('', False)])
def test_goodbye_phrase_match(text, expected):
    from speaker_e2e_ai_test.goodbye_recognizer import contains_goodbye
    assert contains_goodbye(text) == expected


def test_goodbye_audio_without_goodbye_word_is_fail(tmp_path, monkeypatch):
    response = tmp_path / '001.wav'
    weather = tmp_path / '001_weather.wav'
    bye = tmp_path / '001_goodbye.wav'
    wav(weather, [2500] * 16000 + [0] * 16000)
    wav(bye, [2500] * 16000 + [1500] * 16000)
    result = runner.evaluate_weather_recordings({}, 'wake.wav', response, 1, 'weather.mp3', weather,
                                                1, 8, 20, goodbye_response=bye, goodbye_duration=1)
    assert result['status'] == 'FAIL'
    assert result['transcript'] == ''


def test_goodbye_recording_and_metadata_are_never_opened(tmp_path, capsys):
    response = tmp_path / '001.wav'
    weather = tmp_path / '001_weather.wav'
    bye = tmp_path / '001_goodbye.wav'
    wav(weather, [2000] * 16000 + [0] * 16000)
    bye.write_bytes(b'not a wav: must never be opened')
    bye.with_suffix('.capture.json').write_text('invalid JSON: must never be opened')
    result = runner.evaluate_weather_recordings({}, 'wake.wav', response, 1,
        'weather.mp3', weather, 1, 8, 20, goodbye_response=bye, goodbye_duration=1)
    assert result['status'] == 'FAIL'
    log = capsys.readouterr().out
    assert 'chỉ bản thu sau câu hỏi' in log
    assert 'sau byebye=' not in log


def test_first_active_ignores_short_click_before_valid_response(tmp_path):
    import wave
    from speaker_e2e_ai_test.local_audio_check import check_recording
    path = tmp_path/'reply.wav'
    with wave.open(str(path), 'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b'\xe8\x03'*320 + b'\0\0'*15680 + b'\xe8\x03'*16000)
    assert check_recording(path)['first_active_seconds'] == pytest.approx(1., abs=.021)
