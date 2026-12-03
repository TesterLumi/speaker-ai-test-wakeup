import argparse
import json
import pytest
from pathlib import Path

from speaker_e2e_ai_test import wakeup_runner as runner
from speaker_e2e_ai_test.playback_alignment import AlignmentError


def test_alignment_error_still_closes_turn_and_preserves_recording(tmp_path, monkeypatch):
    events=[]
    monkeypatch.setattr(runner,'capture',lambda *a,**k:events.append('record'))
    def grade(*args):raise AlignmentError('Không xác định chắc audio nguồn')
    monkeypatch.setattr(runner,'evaluate_sound_recording',grade)
    def bye(*args):
        events.append('bye')
        return dict(cleanup_status='DONE',cleanup_pending=False)
    monkeypatch.setattr(runner,'play_goodbye',bye)
    result=runner.run_sound_cycle(None,None,Path('input.wav'),tmp_path/'mic.wav',Path('bye.wav'),8,'wakeup')
    assert result['status']=='ERROR' and result['error_kind']=='alignment'
    assert events==['record','bye']
    assert json.loads((tmp_path/'mic.response.json').read_text())['status']=='ERROR'


@pytest.mark.parametrize('error_kind', ['alignment', 'audio'])
def test_errors_do_not_stop_remaining_trials_and_retry_only_replaces_errors(tmp_path, monkeypatch, error_kind):
    monkeypatch.setattr(runner.time,'sleep',lambda _:None)
    monkeypatch.setattr(runner,'build_e2e_speaker_client',lambda _:runner.LocalPlaybackE2ESpeakerClient())
    state=dict(files=['a.wav','b.wav','c.wav'],repeat=1,distance_m=3,mode='wakeup_weather',
               voice_reference='unused',config={'speaker':{}},goodbye_audio='bye.wav',chime_timeout=8,results=[])
    runner.atomic_json(tmp_path/'state.json',state)
    calls=[]
    def cycle(client,matcher,audio,*args):
        calls.append(audio.name)
        if audio.name=='b.wav' and calls.count('b.wav')==1:
            return dict(status='ERROR',infrastructure_error=True,error_kind=error_kind,reason='uncertain',cleanup_pending=False)
        return dict(status='PASS',reason='response',cleanup_pending=False)
    monkeypatch.setattr(runner,'run_sound_cycle',cycle)
    args=argparse.Namespace(resume=str(tmp_path),folder=None,repeat=None,distance=None)
    runner.run(args)
    saved=json.loads((tmp_path/'state.json').read_text())
    assert calls==['a.wav','b.wav','c.wav']
    assert [r['status'] for r in saved['results']]==['PASS','ERROR','PASS']
    args.retry_errors=True
    runner.run(args)
    assert calls==['a.wav','b.wav','c.wav','b.wav']
    saved=json.loads((tmp_path/'state.json').read_text())
    assert len(saved['results'])==3 and saved['results'][1]['attempt']==2
    assert saved['results'][1]['attempt_history'][0]['status']=='ERROR'
    summary=json.loads((tmp_path/'summary.json').read_text())
    assert summary['completed'] and summary['passed']==3 and summary['total_attempts']==4


def test_retry_errors_does_not_start_unattempted_trials(tmp_path,monkeypatch):
    monkeypatch.setattr(runner.time,'sleep',lambda _:None)
    monkeypatch.setattr(runner,'build_e2e_speaker_client',lambda _:runner.LocalPlaybackE2ESpeakerClient())
    state=dict(files=['a.wav','b.wav'],repeat=1,distance_m=3,mode='wakeup_weather',voice_reference='unused',
               config={'speaker':{}},goodbye_audio='bye.wav',chime_timeout=8,
               results=[dict(sequence=1,audio_file='a.wav',status='ERROR',reason='audio')])
    runner.atomic_json(tmp_path/'state.json',state)
    calls=[]
    def cycle(client,matcher,audio,*args):
        calls.append(audio.name)
        return dict(status='PASS',reason='response')
    monkeypatch.setattr(runner,'run_sound_cycle',cycle)
    runner.run(argparse.Namespace(resume=str(tmp_path),folder=None,repeat=None,distance=None,retry_errors=True))
    assert calls==['a.wav']
    assert len(json.loads((tmp_path/'state.json').read_text())['results'])==1


def test_cleanup_failure_does_not_stop_remaining_trials(tmp_path,monkeypatch):
    monkeypatch.setattr(runner.time,'sleep',lambda _:None)
    monkeypatch.setattr(runner,'build_e2e_speaker_client',lambda _:runner.LocalPlaybackE2ESpeakerClient())
    runner.atomic_json(tmp_path/'state.json',dict(files=['a.wav','b.wav'],repeat=1,distance_m=3,
        mode='wakeup_weather',voice_reference='unused',config={'speaker':{}},goodbye_audio='bye.wav',chime_timeout=8,results=[]))
    calls=[]
    def cycle(client,matcher,audio,*args):
        calls.append(audio.name)
        return dict(status='PASS',reason='response',cleanup_pending=audio.name=='a.wav',cleanup_status='ERROR' if audio.name=='a.wav' else 'DONE')
    monkeypatch.setattr(runner,'run_sound_cycle',cycle)
    runner.run(argparse.Namespace(resume=str(tmp_path),folder=None,repeat=None,distance=None))
    assert calls==['a.wav','b.wav']
    summary=json.loads((tmp_path/'summary.json').read_text())
    assert summary['total_tests']==2 and summary['pending_cleanup_tests']==1 and not summary['completed']
