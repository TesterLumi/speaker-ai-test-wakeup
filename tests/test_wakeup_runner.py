import argparse
import csv
import json
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def skip_real_waits(monkeypatch):
    monkeypatch.setattr(runner.time, 'sleep', lambda _: None)


def fake_recording(destination):
    import wave
    with wave.open(str(destination), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b'\0\0' * 32000)
    runner.atomic_json(destination.with_suffix('.capture.json'), {'response_detected': True})


from speaker_e2e_ai_test import wakeup_runner as runner


@pytest.mark.parametrize('data, expected', [
    ({'chime_seconds': 1, 'goodbye_seconds': 30, 'is_correct': True}, 'PASS'),
    ({'chime_seconds': 1, 'goodbye_seconds': 31, 'is_correct': True}, 'PASS'),
    ({'chime_seconds': 1, 'goodbye_seconds': 32, 'is_correct': True}, 'FAIL'),
    ({'chime_seconds': None, 'goodbye_seconds': 25, 'is_correct': True}, 'FAIL'),
    ({'chime_seconds': 9, 'goodbye_seconds': 30, 'is_correct': True}, 'FAIL'),
    ({'chime_seconds': 2, 'goodbye_seconds': 1, 'is_correct': True}, 'FAIL'),
    ({'chime_seconds': 1, 'goodbye_seconds': 25, 'is_correct': False}, 'FAIL'),
    ({'chime_seconds': float('nan'), 'goodbye_seconds': 25, 'is_correct': True}, 'FAIL'),
])
def test_classify(data, expected):
    assert runner.classify(data, 8, 30) == expected


def test_stop_resume_appends_without_duplicate(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr(runner.time, 'sleep', waits.append)
    folder = tmp_path / 'inputs'
    folder.mkdir()
    for name in ('a.wav', 'b.wav'):
        (folder / name).touch()
    monkeypatch.setattr(runner, 'load_config', lambda _: {'speaker': {}, 'evaluator': {}})
    monkeypatch.setattr(runner, 'build_e2e_speaker_client', lambda _: runner.LocalPlaybackE2ESpeakerClient())
    class Judge:
        def _call_gemini_audio(self, *args):
            return dict(is_correct=True, assistant_response_detected=True, assistant_response_seconds=.5, transcript=runner.WAKEUP_RESPONSE)
    monkeypatch.setattr(runner, 'build_e2e_evaluator', lambda _: Judge())
    calls = []
    def capture(*args, **kwargs):
        calls.append(args[1].name)
        if len(calls) == 2:
            raise KeyboardInterrupt
        fake_recording(args[2])
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    goodbye_audio = tmp_path / 'byebye.mp3'
    goodbye_audio.touch()
    args = argparse.Namespace(goodbye_audio=str(goodbye_audio), folder=str(folder), repeat=2, distance=3.5, config='unused',
                              resume=None, output=str(tmp_path / 'runs'), chime_timeout=8, goodbye_timeout=30)
    run_dir = runner.run(args)
    assert len(json.loads((run_dir / 'state.json').read_text())['results']) == 1
    args.resume, args.folder, args.repeat, args.distance = str(run_dir), None, None, None
    runner.run(args)
    state = json.loads((run_dir / 'state.json').read_text())
    assert [r['sequence'] for r in state['results']] == [1, 2, 3, 4]
    assert [r['audio_file'] for r in state['results']] == ['a.wav', 'b.wav', 'a.wav', 'b.wav']
    assert all(r['distance_m'] == 3.5 for r in state['results'])
    assert waits and all(0 < delay <= 3 for delay in waits)
    assert all(row['next_test_delay_seconds'] == 3 for row in state['results'][:-1])
    assert 'next_test_delay_seconds' not in state['results'][-1]
    assert 'next_test_not_before' not in state
    summary = json.loads((run_dir / 'summary.json').read_text())
    assert summary['completed'] and summary['passed'] == 4 and summary['pass_percent'] == 100
    with (run_dir / 'report.csv').open(encoding='utf-8-sig') as stream:
        assert len(list(csv.DictReader(stream))) == 4
    runner.run(args)
    assert len(calls) == 5  # one wakeup capture per trial, one interrupted attempt


def test_report_escapes_audio_name(tmp_path):
    runner.export_report(tmp_path, dict(files=['<script>.wav'], repeat=1, distance_m=1,
        results=[dict(audio_file='<script>.wav', status='FAIL')]))
    assert '&lt;script&gt;.wav' in (tmp_path / 'report.html').read_text()
    assert '<script>' not in (tmp_path / 'report.html').read_text()


def test_capture_keeps_silence_until_full_window(tmp_path, monkeypatch):
    import wave
    clock = [0.0]
    class Stream:
        stopped = closed = False
        def read(self, count):
            clock[0] += 1
            return b'\x00\x00' * count, False
        def stop(self):
            self.stopped = True
        def close(self):
            self.closed = True
    class Process:
        returncode = 0
        def poll(self):
            return 0
    stream = Stream()
    client = runner.LocalPlaybackE2ESpeakerClient()
    monkeypatch.setattr(client, '_select_output_device', lambda: None)
    monkeypatch.setattr(client, '_resolve_input_device', lambda: (None, 'test'))
    monkeypatch.setattr(client, '_open_microphone_stream', lambda **kwargs: stream)
    monkeypatch.setattr(client, '_start_playback_async', lambda _: Process())
    monkeypatch.setattr(runner.time, 'monotonic', lambda: clock[0])
    destination = tmp_path / 'response.wav'
    runner.capture(client, Path('input.wav'), destination, 38)
    assert clock[0] == 39
    assert stream.stopped and stream.closed
    with wave.open(str(destination)) as audio:
        assert audio.getnframes() == 39 * 800


def test_project_credentials_preserve_environment(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    package = project / 'speaker_e2e_ai_test'
    package.mkdir(parents=True)
    monkeypatch.setattr(runner, '__file__', str(package / 'wakeup_runner.py'))
    (project / '.env').write_text('GEMINI_API_KEY=test-local-key\n')
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    runner.load_local_credentials()
    assert runner.os.environ['GEMINI_API_KEY'] == 'test-local-key'
    monkeypatch.setenv('GEMINI_API_KEY', 'test-environment-key')
    runner.load_local_credentials()
    assert runner.os.environ['GEMINI_API_KEY'] == 'test-environment-key'


def test_failed_chime_still_plays_goodbye(tmp_path, monkeypatch):
    played = []
    def fake_capture(client, audio, destination, seconds, **kwargs):
        played.append((audio.name, seconds))
        return 1
    monkeypatch.setattr(runner, 'capture', fake_capture)
    class Judge:
        def _call_gemini_audio(self, case, playback, context):
            if case.test_type == 'wakeup_chime':
                return dict(is_correct=False, chime_seconds=None, reason='Không có tiếng tinh')
            return dict(is_correct=True, goodbye_seconds=2, reason='Tạm biệt')
    result = runner.run_cycle(None, Judge(), Path('wake.wav'), tmp_path / '001.wav',
                              Path('bye.mp3'), 8, 8)
    assert played == [('wake.wav', 8), ('bye.mp3', 8)]
    assert result['status'] == 'FAIL'
    assert result['goodbye_seconds'] == 1


def test_input_goodbye_is_not_accepted_as_response(tmp_path, monkeypatch):
    class Judge:
        def _call_gemini_audio(self, *args):
            return dict(is_correct=True, goodbye_seconds=0.5)
    ok, timestamp, _ = runner.judge_phase(Judge(), Path('bye.mp3'), tmp_path / 'bye.wav',
                                          1, 'wakeup_goodbye', 8)
    assert not ok and timestamp == -0.5


def test_goodbye_played_before_any_ai_request(tmp_path, monkeypatch):
    events = []
    def fake_capture(client, audio, destination, seconds, **kwargs):
        events.append(('play', audio.name))
        return 1
    monkeypatch.setattr(runner, 'capture', fake_capture)
    class Judge:
        def _call_gemini_audio(self, case, playback, context):
            events.append(('judge', case.test_type))
            return dict(is_correct=True, chime_seconds=1.1, goodbye_seconds=2)
    assert runner.run_cycle(None, Judge(), Path('wake.wav'), tmp_path / '001.wav',
                            Path('bye.mp3'), 8, 8)['status'] == 'PASS'
    assert events == [('play', 'wake.wav'), ('play', 'bye.mp3'),
                      ('judge', 'wakeup_chime'), ('judge', 'wakeup_goodbye')]


def test_chime_timestamp_tolerates_small_ai_rounding(tmp_path):
    class Judge:
        def _call_gemini_audio(self, *args):
            return dict(is_correct=True, chime_seconds=0.91)
    ok, _, _ = runner.judge_phase(Judge(), Path('wake.wav'), tmp_path / 'wake.wav',
                                  1, 'wakeup_chime', 8)
    assert ok


def test_gemini_accepts_single_evaluation_wrapped_in_array(tmp_path, monkeypatch):
    from speaker_e2e_ai_test import e2e_evaluator as module
    from speaker_e2e_ai_test.e2e_models import E2ETestCase, E2EPlaybackResult
    import io
    audio = tmp_path / 'response.wav'
    audio.write_bytes(b'audio')
    monkeypatch.setenv('GEMINI_API_KEY', 'test-key')
    evaluator = module.GeminiAudioEvaluator('test-model', fallback_models=[])
    result = {'is_correct': True, 'chime_seconds': 2}
    body = json.dumps({'candidates': [{'content': {'parts': [{'text': json.dumps([result])}]}}]}).encode()
    monkeypatch.setattr(module.urllib.request, 'urlopen', lambda *args, **kwargs: io.BytesIO(body))
    case = E2ETestCase(test_case_id='test', audio_file='input.wav', utterance_text='Wake',
                      test_type='wakeup_chime', expected_result='Chime')
    playback = E2EPlaybackResult(playback_started_at='', response_started_at=None, latency_ms=None,
        response_audio_path=str(audio), response_text='', actual_result='')
    assert evaluator._call_gemini_audio(case, playback, {}) == result
    assert evaluator.fallback_models == []


def test_resume_retries_api_errors_and_keeps_attempt_history(tmp_path, monkeypatch):
    folder = tmp_path / 'wake'
    folder.mkdir()
    (folder / 'a.wav').touch()
    bye = tmp_path / 'bye.mp3'
    bye.touch()
    monkeypatch.setattr(runner, 'load_config', lambda _: {'speaker': {}, 'evaluator': {}})
    monkeypatch.setattr(runner, 'build_e2e_speaker_client', lambda _: runner.LocalPlaybackE2ESpeakerClient())
    def capture(*args, **kwargs):
        fake_recording(args[2])
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    calls = [0]
    class Judge:
        def _call_gemini_audio(self, *args):
            calls[0] += 1
            if calls[0] == 1:
                raise RuntimeError('Gemini API HTTP 429 quota exceeded')
            return dict(is_correct=True, assistant_response_detected=True, assistant_response_seconds=.5)
    monkeypatch.setattr(runner, 'build_e2e_evaluator', lambda _: Judge())
    args = argparse.Namespace(folder=str(folder), repeat=1, distance=0.5, config='unused',
        goodbye_audio=str(bye), resume=None, output=str(tmp_path / 'runs'), chime_timeout=8, goodbye_timeout=8)
    run_dir = runner.run(args)
    assert json.loads((run_dir / 'state.json').read_text())['results'][0]['infrastructure_error']
    args.resume, args.folder, args.repeat, args.distance = str(run_dir), None, None, None
    runner.run(args)
    row = json.loads((run_dir / 'state.json').read_text())['results'][0]
    assert row['sequence'] == 1 and row['status'] == 'PASS' and row['attempt'] == 2
    assert row['attempt_history'][0]['infrastructure_error']
    assert row['response_audio_path'] != row['attempt_history'][0]['response_audio_path']
    summary = json.loads((run_dir / 'summary.json').read_text())
    assert summary['total_tests'] == 1 and summary['total_attempts'] == 2
    assert summary['infrastructure_errors'] == 0


@pytest.mark.parametrize('weather_detected,weather_seconds,expected', [
    (True, 1.5, 'PASS'), (False, 1.5, 'PASS'), (True, .5, 'PASS')])
def test_weather_flow_order_and_pass_criteria(tmp_path, monkeypatch, weather_detected, weather_seconds, expected):
    played = []
    def capture(client, audio, destination, seconds, **kwargs):
        played.append(audio.name)
        fake_recording(destination)
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    class Judge:
        def _call_gemini_audio(self, case, playback, context):
            assert case.test_type == 'wakeup_weather'
            assert played == ['wake.wav', 'weather.mp3', 'bye.mp3']
            return dict(is_correct=True, chime_detected=True, chime_seconds=.5, weather_seconds=weather_seconds,
                        weather_response_detected=weather_detected)
    result = runner.run_weather_cycle(None, Judge(), Path('wake.wav'), tmp_path / '001.wav',
        Path('weather.mp3'), Path('bye.mp3'), 8, 20, 2)
    assert result['status'] == expected
    # The goodbye response is neither requested from the judge nor part of the verdict.
    assert 'goodbye_seconds' not in result


def test_no_candidate_chime_skips_weather(tmp_path, monkeypatch):
    played = []
    def capture(client, audio, destination, seconds, **kwargs):
        played.append(audio.name)
        fake_recording(destination)
        runner.atomic_json(destination.with_suffix('.capture.json'), {'response_detected': False})
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    result = runner.run_weather_cycle(None, None, Path('wake.wav'), tmp_path / '001.wav',
        Path('weather.mp3'), Path('bye.mp3'), 8, 20, 2)
    assert played == ['wake.wav', 'bye.mp3'] and result['status'] == 'FAIL'


def test_preroll_keeps_original_and_prepares_pcm(tmp_path):
    import wave
    if not runner.shutil.which('ffmpeg'):
        pytest.skip('ffmpeg unavailable')
    original = tmp_path / 'wake.wav'
    with wave.open(str(original), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b'\0\0' * 16000)
    original_bytes = original.read_bytes()
    prepared = runner.prepare_playback(original, tmp_path / 'cache', .7)
    with wave.open(str(prepared)) as output:
        assert output.getframerate() == 48000
        assert output.getnframes() / output.getframerate() == pytest.approx(1.7, abs=.001)
    assert original.read_bytes() == original_bytes
    assert runner.prepare_playback(original, tmp_path / 'cache', .7) == prepared


def test_crop_reply_excludes_input_audio(tmp_path):
    import wave
    source = tmp_path / 'raw.wav'
    target = tmp_path / 'reply.wav'
    with wave.open(str(source), 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b'\x01\x00' * 16000 + b'\x02\x00' * 16000)
    assert runner.crop_reply(source, target, 1) == 1
    with wave.open(str(target)) as audio:
        assert audio.getnframes() == 16000
        assert audio.readframes(16000) == b'\x02\x00' * 16000


def test_rejudge_api_error_uses_saved_audio_without_replaying(tmp_path, monkeypatch):
    run_dir = tmp_path / 'run'
    responses = run_dir / 'response_audio'
    responses.mkdir(parents=True)
    source = responses / '000001.wav'
    weather_reply = responses / '000001_weather.wav'
    input_audio = tmp_path / 'wake.wav'
    weather_audio = tmp_path / 'weather.mp3'
    bye_audio = tmp_path / 'bye.mp3'
    for p in (input_audio, weather_audio, bye_audio):
        p.touch()
    for p, audio in ((source, input_audio), (weather_reply, weather_audio)):
        fake_recording(p)
        runner.atomic_json(p.with_suffix('.capture.json'), dict(playback_seconds=1,
                          response_detected=True, source_audio=str(audio)))
    state = dict(files=[str(input_audio)], repeat=1, distance_m=.5,
        mode='wakeup_weather', weather_audio=str(weather_audio), goodbye_audio=str(bye_audio),
        chime_timeout=8, weather_timeout=20, goodbye_timeout=2,
        config={'speaker': {}, 'evaluator': {}}, results=[dict(sequence=1, audio_file='wake.wav',
            status='FAIL', infrastructure_error=True, reason='RuntimeError: Gemini API HTTP 503',
            response_audio_path=str(source))])
    runner.atomic_json(run_dir / 'state.json', state)
    monkeypatch.setattr(runner, 'build_e2e_speaker_client', lambda _: runner.LocalPlaybackE2ESpeakerClient())
    def unexpected_playback(*args, **kwargs):
        raise AssertionError('Review must not replay recorded trials')
    monkeypatch.setattr(runner, 'capture', unexpected_playback)
    class Judge:
        def _call_gemini_audio(self, *args):
            return dict(is_correct=True, chime_detected=True, chime_seconds=.5, weather_seconds=1.5,
                        weather_response_detected=True)
    monkeypatch.setattr(runner, 'build_e2e_evaluator', lambda _: Judge())
    args = argparse.Namespace(resume=str(run_dir), folder=None, repeat=None, distance=None, rejudge=True)
    runner.run(args)
    row = json.loads((run_dir / 'state.json').read_text())['results'][0]
    assert row['status'] == 'PASS' and row['evaluation_version'] == 'any_assistant_response_v6'
    assert not row.get('attempt_history')
    assert row['evaluation_history'][0]['status'] == 'FAIL'


def test_report_separates_api_errors_from_speaker_failures(tmp_path):
    state = dict(files=['a.wav', 'b.wav', 'c.wav'], repeat=1, distance_m=.5, results=[
        dict(status='PASS'), dict(status='FAIL'),
        dict(status='FAIL', infrastructure_error=True, reason='Gemini API HTTP 429')])
    runner.export_report(tmp_path, state)
    summary = json.loads((tmp_path / 'summary.json').read_text())
    assert (summary['passed'], summary['failed'], summary['errors']) == (1, 1, 1)
    assert summary['evaluated_pass_percent'] == 50
    assert not summary['completed'] and summary['capture_completed']
    with (tmp_path / 'report.csv').open(encoding='utf-8-sig') as stream:
        assert [r['status'] for r in csv.DictReader(stream)] == ['PASS', 'FAIL', 'ERROR']


def test_weather_uses_fast_playback_without_recalibration(tmp_path, monkeypatch):
    options = []
    def capture(client, audio, destination, seconds, **kwargs):
        options.append((audio.name, kwargs))
        fake_recording(destination)
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    class Judge:
        def _call_gemini_audio(self, *args):
            return dict(is_correct=True, chime_detected=True, chime_seconds=.5, weather_seconds=1.5,
                        weather_response_detected=True)
    runner.run_weather_cycle(None, Judge(), Path('wake.wav'), tmp_path / '001.wav',
        Path('weather.mp3'), Path('bye.mp3'), 8, 20, 2)
    assert options[0][1]['silence_stop_seconds'] == .1
    assert options[1][0] == 'weather.mp3'
    assert options[1][1]['playback_preroll_seconds'] == .05
    assert options[1][1]['playback_warmup_seconds'] == .05
    assert options[1][1]['calibrate'] is False
    assert 'playback_warmup_seconds' not in options[0][1]


@pytest.mark.parametrize('confirmed,timestamp,expected', [
    (True, .5, 'PASS'), (False, .5, 'FAIL'), (True, None, 'FAIL'), (True, 1.5, 'FAIL')])
def test_chime_passes_without_weather(tmp_path, monkeypatch, confirmed, timestamp, expected):
    def capture(client, audio, destination, seconds, **kwargs):
        fake_recording(destination)
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    class Judge:
        def _call_gemini_audio(self, *args):
            # Chime alone is sufficient; weather and overall content score cannot veto it.
            return dict(is_correct=False, chime_detected=confirmed, chime_seconds=timestamp,
                        weather_seconds=None, weather_response_detected=False)
    result = runner.run_weather_cycle(None, Judge(), Path('wake.wav'), tmp_path / '001.wav',
        Path('weather.mp3'), Path('bye.mp3'), 8, 20, 2)
    assert result['status'] == expected
    assert result['weather_status'] == 'NOT_CONFIRMED'


@pytest.mark.parametrize('confirmed,timestamp,expected', [
    (True, .5, 'PASS'),  # acknowledgement alone is sufficient
    (True, 1.5, 'PASS'),  # speech in the second reply phase also proves wakeup
    (False, 1.5, 'FAIL'),  # background speech is not confirmed as assistant speech
    (True, None, 'FAIL'),
    (True, -1, 'FAIL'),
    (True, 30, 'FAIL'),
])
def test_speech_passes_regardless_of_weather(tmp_path, monkeypatch, confirmed, timestamp, expected):
    def capture(client, audio, destination, seconds, **kwargs):
        fake_recording(destination)
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    class Judge:
        def _call_gemini_audio(self, *args):
            return dict(chime_detected=False, chime_seconds=None,
                assistant_response_detected=confirmed, assistant_response_seconds=timestamp,
                weather_response_detected=False, weather_seconds=None,
                transcript='Xin lỗi, tôi chưa nghe rõ. Bạn nói lại nhé.')
    result = runner.run_weather_cycle(None, Judge(), Path('wake.wav'), tmp_path / '001.wav',
        Path('weather.mp3'), Path('bye.mp3'), 8, 20, 2)
    assert result['status'] == expected
    assert result['weather_status'] == 'NOT_CONFIRMED'
    assert result['assistant_response_detected'] == (expected == 'PASS')


def test_microphone_recovery_refreshes_device_index(monkeypatch):
    import sys
    import types
    class PortAudioError(Exception): pass
    events = []
    monkeypatch.setitem(sys.modules, 'sounddevice', types.SimpleNamespace(
        PortAudioError=PortAudioError, _terminate=lambda: events.append('terminate'),
        _initialize=lambda: events.append('initialize'),
        query_devices=lambda: [{'name': 'Jabra', 'max_input_channels': 1}]))
    monkeypatch.setattr(runner.time, 'sleep', lambda _: None)
    class Client:
        microphone_device = 'Jabra'
        _resolved_input_device = (8, 'Jabra')
        def _resolve_input_device(self): return self._resolved_input_device
        def _open_microphone_stream(self, device, start):
            events.append(device)
            if device == 8: raise PortAudioError('stale device')
            return 'opened'
    assert runner.open_microphone_with_recovery(Client()) == 'opened'
    assert events == [8, 'terminate', 'initialize', 0]


def test_microphone_recovery_does_not_fallback_to_wrong_mic(monkeypatch):
    import sys
    import types
    class PortAudioError(Exception): pass
    monkeypatch.setitem(sys.modules, 'sounddevice', types.SimpleNamespace(
        PortAudioError=PortAudioError, _terminate=lambda: None, _initialize=lambda: None,
        query_devices=lambda: [{'name': 'MacBook', 'max_input_channels': 1}]))
    monkeypatch.setattr(runner.time, 'sleep', lambda _: None)
    class Client:
        microphone_device = 'Jabra'
        def _resolve_input_device(self): return 0, 'Jabra'
        def _open_microphone_stream(self, **kwargs): raise PortAudioError('device lost')
    with pytest.raises(RuntimeError, match='Jabra'):
        runner.open_microphone_with_recovery(Client())


@pytest.mark.parametrize('ack_time,weather_detected,expected', [
    (.5, True, 'PASS'), (.5, False, 'PASS'), (1.5, True, 'PASS'), (None, True, 'PASS')])
def test_confirmed_reply_in_either_phase_is_sufficient(tmp_path, monkeypatch, ack_time, weather_detected, expected):
    def capture(client, audio, destination, seconds, **kwargs):
        fake_recording(destination)
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    class Judge:
        def _call_gemini_audio(self, *args):
            return dict(chime_detected=False, chime_seconds=None,
                assistant_response_detected=ack_time is not None, assistant_response_seconds=ack_time,
                weather_response_detected=weather_detected, weather_seconds=1.5,
                transcript='Có em. Hôm nay trời nắng, nhiệt độ 28 độ.')
    result = runner.run_weather_cycle(None, Judge(), Path('wake.wav'), tmp_path / '001.wav',
        Path('weather.mp3'), Path('bye.mp3'), 8, 20, 2)
    assert result['status'] == expected


@pytest.mark.parametrize('data,expected', [
    (dict(is_correct=True, assistant_response_detected=True, assistant_response_seconds=.5), 'PASS'),
    (dict(is_correct=False, assistant_response_detected=True, assistant_response_seconds=.5), 'FAIL'),
    (dict(is_correct=True, chime_detected=True, chime_seconds=.5), 'FAIL'),
    (dict(is_correct=True, assistant_response_detected=True, assistant_response_seconds=-1), 'FAIL'),
    (dict(is_correct=True, assistant_response_detected=True, assistant_response_seconds=float('nan')), 'FAIL'),
    (dict(is_correct=True, assistant_response_detected=True, assistant_response_seconds=9), 'FAIL'),
])
def test_wakeup_only_requires_expected_reply(tmp_path, monkeypatch, data, expected):
    played = []
    def capture(client, audio, destination, seconds, **kwargs):
        played.append(audio.name)
        fake_recording(destination)
        assert kwargs['silence_stop_seconds'] == 1.2
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    class Judge:
        def _call_gemini_audio(self, case, playback, context):
            assert case.test_type == 'wakeup_response'
            assert case.expected_result == runner.WAKEUP_RESPONSE
            assert playback.response_audio_path.endswith('_wake_reply.wav')
            return data
    result = runner.run_wakeup_cycle(None, Judge(), Path('wake.wav'), tmp_path / '001.wav', 8)
    assert played == ['wake.wav']
    assert result['status'] == expected
