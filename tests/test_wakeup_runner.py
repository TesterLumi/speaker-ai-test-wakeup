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
        output.writeframes(b'\xe8\x03' * 32000)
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
    def prepare(audio, cache, preroll):
        cache.mkdir(parents=True, exist_ok=True)
        target = cache / (audio.stem + '.wav')
        fake_recording(target)
        return target
    monkeypatch.setattr(runner, 'prepare_playback', prepare)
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
            return dict(assistant_sound_detected=True, assistant_sound_seconds=.1, chime_detected=True, chime_seconds=.5, weather_seconds=1.5, weather_response_detected=True, is_correct=True, transcript='Hôm nay trời nắng')
    monkeypatch.setattr(runner, 'build_e2e_evaluator', lambda _: Judge())
    calls = []
    def capture(*args, **kwargs):
        calls.append(args[1].name)
        if len(calls) == 3:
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
    saved = json.loads((run_dir / 'state.json').read_text())
    saved['next_test_not_before'] = runner.time.time() + 100
    runner.atomic_json(run_dir / 'state.json', saved)
    args.resume, args.folder, args.repeat, args.distance = str(run_dir), None, None, None
    runner.run(args)
    state = json.loads((run_dir / 'state.json').read_text())
    assert [r['sequence'] for r in state['results']] == [1, 2, 3, 4]
    assert [r['audio_file'] for r in state['results']] == ['a.wav', 'b.wav', 'a.wav', 'b.wav']
    assert all(r['distance_m'] == 3.5 for r in state['results'])
    assert waits and all(0 < delay <= 2 for delay in waits)
    assert all(1 <= row['next_test_delay_seconds'] <= 2 for row in state['results'][:-1])
    assert state['results'][-1]['next_test_delay_seconds'] == 0
    assert 'next_test_not_before' not in state
    summary = json.loads((run_dir / 'summary.json').read_text())
    assert summary['completed'] and summary['passed'] == 4 and summary['pass_percent'] == 100
    with (run_dir / 'report.csv').open(encoding='utf-8-sig') as stream:
        assert len(list(csv.DictReader(stream))) == 4
    runner.run(args)
    assert len(calls) == 9  # three captures per completed trial, one interrupted attempt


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
            return dict(assistant_sound_detected=True, assistant_sound_seconds=.1, is_correct=True, chime_detected=True, chime_seconds=.5, weather_seconds=1.5,
                        weather_response_detected=True)
    monkeypatch.setattr(runner, 'build_e2e_evaluator', lambda _: Judge())
    args = argparse.Namespace(resume=str(run_dir), folder=None, repeat=None, distance=None, rejudge=True)
    runner.run(args)
    row = json.loads((run_dir / 'state.json').read_text())['results'][0]
    assert row['status'] == 'PASS' and row['evaluation_version'] == 'local_question_only_v4'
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
            return dict(assistant_sound_detected=True, assistant_sound_seconds=.1, is_correct=True, chime_detected=True, chime_seconds=.5, weather_seconds=1.5,
                        weather_response_detected=True)
    runner.run_weather_cycle(None, Judge(), Path('wake.wav'), tmp_path / '001.wav',
        Path('weather.mp3'), Path('bye.mp3'), 8, 20, 2)
    assert options[0][1]['stop_on_silence'] is False
    assert options[1][0] == 'weather.mp3'
    assert options[1][1]['playback_preroll_seconds'] == .05
    assert options[1][1]['playback_warmup_seconds'] == .05
    assert options[1][1]['calibrate'] is False
    assert 'playback_warmup_seconds' not in options[0][1]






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






def test_report_counts_failures_per_audio_without_retry_duplicates(tmp_path):
    state = dict(files=['a.wav', 'b.wav', 'unused.wav'], repeat=3, distance_m=1,
        results=[dict(audio_file='a.wav', status='FAIL'),
                 dict(audio_file='a.wav', status='PASS', attempt_history=[{'status': 'FAIL'}]),
                 dict(audio_file='b.wav', status='FAIL'),
                 dict(audio_file='b.wav', status='FAIL', infrastructure_error=True)])
    runner.export_report(tmp_path, state)
    summary = json.loads((tmp_path / 'summary.json').read_text())
    by_audio = {r['audio_file']: r for r in summary['by_audio']}
    assert by_audio['a.wav'] == dict(audio_file='a.wav', total_tests=2, passed=1, failed=1, errors=0)
    assert by_audio['b.wav']['failed'] == 1 and by_audio['b.wav']['errors'] == 1
    assert by_audio['unused.wav']['total_tests'] == 0
    assert sum(r['failed'] for r in summary['by_audio']) == summary['failed']
    with (tmp_path / 'audio_summary.csv').open(encoding='utf-8-sig') as stream:
        assert len(list(csv.DictReader(stream))) == 3
    assert 'Số lần FAIL theo file wakeup' in (tmp_path / 'report.html').read_text()


def test_continuous_sequence_preserves_both_commands_without_restart(tmp_path, monkeypatch):
    import wave
    from types import SimpleNamespace
    wake, weather, bye = (tmp_path / name for name in ('wake.wav', 'weather.wav', 'bye.wav'))
    for p in (wake, weather, bye):
        fake_recording(p)
    def prepare(audio, cache, preroll):
        cache.mkdir(parents=True, exist_ok=True)
        return audio
    monkeypatch.setattr(runner, 'prepare_playback', prepare)
    played = []
    def capture(client, audio, destination, seconds, **kwargs):
        played.append(audio)
        if len(played) == 1:
            with wave.open(str(audio)) as combined:
                assert combined.getnframes() == 64000
                assert combined.readframes(64000) == b'\xe8\x03' * 64000
            assert kwargs['playback_preroll_seconds'] == 0
        fake_recording(destination)
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    client = SimpleNamespace(complete_pcm_playback=True, playback_preroll_seconds=.7)
    result = runner.run_weather_cycle(client, {}, wake, tmp_path / '001.wav', weather, bye, 8, 20, 2)
    assert len(played) == 2  # one continuous wake+weather playback, then goodbye
    assert played[-1] == bye
    assert result['status'] == 'PASS'


def test_two_suites_resume_at_noise_boundary(tmp_path, monkeypatch):
    folder, noise = tmp_path / 'wake', tmp_path / 'noise'
    folder.mkdir()
    noise.mkdir()
    for path in (folder / 'a.wav', noise / 'n.wav', tmp_path / 'bye.wav', tmp_path / 'weather.wav'):
        path.touch()
    monkeypatch.setattr(runner, 'load_config', lambda _: {'speaker': {}})
    monkeypatch.setattr(runner, 'build_e2e_speaker_client', lambda _: runner.LocalPlaybackE2ESpeakerClient())
    events = []
    def wake(*args):
        events.append('wakeup')
        return dict(status='PASS', reason='reply', wakeup_response_latency_ms=1500)
    interrupted = [False]
    def negative(*args):
        if not interrupted[0]:
            interrupted[0] = True
            raise KeyboardInterrupt
        events.append('noise')
        return dict(status='PASS', reason='quiet', monitored_seconds=8)
    monkeypatch.setattr(runner, 'run_weather_cycle', wake)
    monkeypatch.setattr(runner, 'run_noise_cycle', negative)
    args = argparse.Namespace(folder=str(folder), noise_folder=str(noise), repeat=2, distance=.5,
        environment='quiet', config='unused', resume=None, output=str(tmp_path/'runs'),
        chime_timeout=8, goodbye_timeout=2, goodbye_audio=str(tmp_path/'bye.wav'),
        weather_audio=str(tmp_path/'weather.wav'))
    run_dir = runner.run(args)
    state = json.loads((run_dir/'state.json').read_text())
    assert len(state['results']) == 2
    assert state['inter_test_delay_min_seconds'] == 1
    assert state['inter_test_delay_max_seconds'] == 2
    args.resume = str(run_dir)
    args.folder = args.noise_folder = args.repeat = args.distance = None
    runner.run(args)
    state = json.loads((run_dir/'state.json').read_text())
    assert events == ['wakeup', 'wakeup', 'noise', 'noise']
    assert [r['test_type'] for r in state['results']] == events
    summary = json.loads((run_dir/'summary.json').read_text())
    assert summary['planned_tests'] == 4 and summary['completed']
    groups = {g['test_type']: g for g in summary['by_test_type']}
    assert groups['wakeup']['mean_wakeup_response_latency_ms'] == 1500
    assert groups['noise']['monitored_seconds'] == 16
    runner.run(args)
    assert len(events) == 4


@pytest.mark.parametrize('sound,status', [(True, 'FAIL'), (False, 'PASS')])
def test_noise_uses_acknowledgement_not_energy_or_goodbye(tmp_path, monkeypatch, sound, status):
    import wave
    import numpy as np
    from types import SimpleNamespace
    from speaker_e2e_ai_test import voice_matcher
    monkeypatch.setattr(voice_matcher, 'decode', lambda _: np.zeros(16000))
    audio = tmp_path/'noise.wav'
    audio.touch()
    played = []
    def record(client, audio, destination, seconds, **kwargs):
        played.append(audio.name)
        assert kwargs['stop_on_silence'] is False
        with wave.open(str(destination), 'wb') as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(16000)
            # Loud noise alone must not fail: both cases have identical energy.
            out.writeframes(b'\xe8\x03'*32000)
        runner.atomic_json(destination.with_suffix('.capture.json'), {'threshold': 500})
        return 1
    count = [0]
    def recognize(*args):
        count[0] += 1
        detected = sound and count[0] == 2
        return dict(detected=detected, onset_seconds=.1 if detected else None,
                    transcript='Dạ em nghe rồi. Tạm biệt.' if detected else '', detector='test_asr', score=None)
    matcher = SimpleNamespace(reference='voice_test.mp3', check=lambda *a: dict(detected=False),
                              recognizer=SimpleNamespace(check=recognize))
    monkeypatch.setattr(runner, 'capture', record)
    def goodbye(client, audio, cache):
        played.append(audio.name)
        return dict(cleanup_status='DONE', cleanup_pending=False)
    monkeypatch.setattr(runner, 'play_goodbye', goodbye)
    result = runner.run_noise_cycle(None, {}, audio, tmp_path/'response.wav', tmp_path/'bye.wav', 8, 2, matcher)
    assert result['status'] == status
    assert played == ['noise.wav', 'bye.wav']
    assert result['monitored_seconds'] == 2
    assert result['noise_source_checked']
    assert result['noise_observation_scope'] == 'during_and_after_playback_before_goodbye'


def test_latency_includes_question_but_not_played_audio(tmp_path):
    import wave
    source = tmp_path/'response.wav'
    weather = tmp_path/'response_weather.wav'
    with wave.open(str(weather), 'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b'\xe8\x03'*32000 + b'\0\0'*8000 + b'\xe8\x03'*16000)
    runner.atomic_json(weather.with_suffix('.capture.json'), {'wakeup_to_question_end_seconds': 1.5})
    result = runner.evaluate_weather_recordings({}, Path('wake.wav'), source, 2,
        Path('weather.wav'), weather, 2, 8, 20)
    assert result['status'] == 'PASS'
    assert result['wakeup_response_latency_ms'] == pytest.approx(2000, abs=21)


def test_separate_noise_report_excludes_wakeup_and_counts_errors(tmp_path):
    state = dict(files=['wake.wav'], noise_files=['n1.wav', 'n2.wav'], repeat=2, distance_m=.5,
                 test_environment='Phòng thử', results=[
        dict(test_type='wakeup', audio_file='wake.wav', status='FAIL'),
        dict(test_type='noise', audio_file='n1.wav', status='FAIL', transcript='Dạ em nghe rồi. Tạm biệt.'),
        dict(test_type='noise', audio_file='n1.wav', status='PASS'),
        dict(test_type='noise', audio_file='n2.wav', status='ERROR', infrastructure_error=True)])
    runner.export_report(tmp_path, state)
    summary = json.loads((tmp_path/'noise_summary.json').read_text())
    assert (summary['planned_tests'], summary['total_tests']) == (4, 3)
    assert (summary['passed'], summary['failed'], summary['errors']) == (1, 1, 1)
    assert summary['pass_percent'] == summary['fail_percent'] == 50
    assert summary['test_environment'] == 'Phòng thử'
    stats = {x['audio_file']: x for x in summary['by_audio']}
    assert stats['n1.wav']['failed'] == 1 and stats['n2.wav']['errors'] == 1
    assert 'wake.wav' not in stats
    with (tmp_path/'noise_report.csv').open(encoding='utf-8-sig') as file:
        rows = list(csv.DictReader(file))
        assert len(rows) == 3 and all(x['test_type'] == 'noise' for x in rows)
    report = (tmp_path/'noise_report.html').read_text()
    assert 'wake.wav' not in report and 'Dạ em nghe rồi. Tạm biệt.' in report
    assert 'Phòng thử' in report


def test_noise_source_with_acknowledgement_is_rejected_before_playback(tmp_path, monkeypatch):
    import numpy as np
    from types import SimpleNamespace
    from speaker_e2e_ai_test import voice_matcher
    audio = tmp_path/'invalid.wav'
    audio.touch()
    monkeypatch.setattr(voice_matcher, 'decode', lambda _: np.zeros(16000))
    matcher = SimpleNamespace(check=lambda *a: {'detected': True})
    def unexpected(*args, **kwargs):
        raise AssertionError('Invalid source must not be played')
    monkeypatch.setattr(runner, 'capture', unexpected)
    with pytest.raises(ValueError, match='chứa âm/lời xác nhận'):
        runner.run_noise_cycle(None, {}, audio, tmp_path/'reply.wav', tmp_path/'bye.wav', 8, 5, matcher)


def test_change_repeat_preserves_existing_wakeup_prefix():
    state=dict(files=['a.wav','b.wav'],noise_files=['n.wav'],repeat=20,results=[{'sequence':1}]*4)
    runner.change_repeat(state,10)
    assert state['repeat']==10 and len(runner.trial_plan(state))==30
    assert len(state['results'])==4 and state['repeat_history'][0]['previous_repeat']==20


def test_change_repeat_refuses_to_remap_saved_noise_results():
    state=dict(files=['a.wav'],noise_files=['n.wav'],repeat=20,results=[{}]*21)
    with pytest.raises(ValueError,match='thay đổi các lượt'):
        runner.change_repeat(state,15)
    assert state['repeat']==20 and len(state['results'])==21
