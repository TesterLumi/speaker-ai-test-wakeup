import argparse
import json
import subprocess
from types import SimpleNamespace

from speaker_e2e_ai_test import wakeup_runner as runner


def test_timeout_uses_fallback_without_opening_mic(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'prepare_playback', lambda *args: tmp_path/'bye.wav')
    monkeypatch.setattr(runner, 'wav_seconds', lambda _: 3.)
    monkeypatch.setattr(runner.shutil, 'which', lambda _: '/usr/bin/afplay')
    commands = []
    def run(command, **kwargs):
        commands.append(command)
        assert kwargs['timeout'] == 13
        if len(commands) == 1:
            raise subprocess.TimeoutExpired(command, kwargs['timeout'])
    monkeypatch.setattr(runner.subprocess, 'run', run)
    client = SimpleNamespace(output_device_name='Test Speaker', _select_output_device=lambda: None)
    result = runner.play_goodbye(client, tmp_path/'bye.mp3', tmp_path)
    assert result == dict(cleanup_status='DONE', cleanup_backend='afplay', cleanup_pending=False, cleanup_error='')
    assert len(commands) == 2 and commands[1][0] == '/usr/bin/afplay'


def test_both_backends_fail_with_bounded_attempts(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'prepare_playback', lambda *args: tmp_path/'bye.wav')
    monkeypatch.setattr(runner, 'wav_seconds', lambda _: 3.)
    monkeypatch.setattr(runner.shutil, 'which', lambda _: '/usr/bin/afplay')
    calls = []
    def fail(command, **kwargs):
        calls.append(command)
        raise subprocess.TimeoutExpired(command, kwargs['timeout'])
    monkeypatch.setattr(runner.subprocess, 'run', fail)
    client = SimpleNamespace(output_device_name='Test Speaker', _select_output_device=lambda: None)
    result = runner.play_goodbye(client, tmp_path/'bye.mp3', tmp_path)
    assert result['cleanup_pending'] and result['cleanup_status'] == 'ERROR'
    assert len(calls) == 2


def test_resume_only_retries_pending_goodbye_not_successful_wakeup(tmp_path, monkeypatch):
    state = dict(files=['wake.wav'], repeat=1, distance_m=.5, mode='wakeup_weather',
                 config={'speaker': {}}, goodbye_audio='bye.mp3',
                 results=[dict(sequence=1, status='PASS', cleanup_pending=True, audio_file='wake.wav')])
    runner.atomic_json(tmp_path/'state.json', state)
    monkeypatch.setattr(runner, 'build_e2e_speaker_client', lambda _: runner.LocalPlaybackE2ESpeakerClient())
    calls = []
    def goodbye(*args):
        calls.append(args[1].name)
        return dict(cleanup_pending=False, cleanup_status='DONE')
    monkeypatch.setattr(runner, 'play_goodbye', goodbye)
    def unexpected(*args, **kwargs):
        raise AssertionError('Must not replay wakeup')
    monkeypatch.setattr(runner, 'capture', unexpected)
    runner.run(argparse.Namespace(resume=str(tmp_path), folder=None, repeat=None, distance=None))
    saved = json.loads((tmp_path/'state.json').read_text())
    assert calls == ['bye.mp3']
    assert len(saved['results']) == 1 and saved['results'][0]['status'] == 'PASS'
    assert not saved['results'][0]['cleanup_pending']
