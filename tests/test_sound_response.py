import wave

import pytest

from speaker_e2e_ai_test.sound_response import SoundResponseMatcher
from speaker_e2e_ai_test import wakeup_runner as runner


@pytest.mark.parametrize('kind,has_response,status', [('wakeup',True,'PASS'),('wakeup',False,'FAIL'),
                                                    ('noise',True,'FAIL'),('noise',False,'PASS')])
def test_same_sound_has_opposite_result_and_excludes_input(tmp_path, monkeypatch, kind, has_response, status):
    source = tmp_path/'input.wav'
    response = tmp_path/'reply.wav'
    def write(path, data):
        with wave.open(str(path),'wb') as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(data)
    write(source, b'\xe8\x03'*16000)
    write(response, b'\xe8\x03'*16000+b'\0\0'*8000+
          (b'\xe8\x03' if has_response else b'\0\0')*16000)
    runner.atomic_json(response.with_suffix('.capture.json'), dict(playback_seconds=1,
        playback_end_recording_seconds=1, source_audio=str(source)))
    monkeypatch.setattr(runner,'prepare_playback',lambda *args:source)
    monkeypatch.setattr(runner, 'acoustic_playback_end', lambda *a: dict(acoustic_end_seconds=1., alignment_score=1., alignment_method='test'))
    result=runner.evaluate_sound_recording(response,SoundResponseMatcher(),kind)
    assert result['status']==status and result['assistant_response_detected']==has_response
    assert result['transcript']==''
    if has_response:
        assert result['assistant_response_seconds']==pytest.approx(.5,abs=.02)


def test_short_click_does_not_qualify_and_live_waits_for_silence():
    matcher=SoundResponseMatcher()
    assert not matcher.check(b'\xe8\x03'*160+b'\0\0'*16000,require_silence=False)['detected']
    speech=b'\xe8\x03'*16000
    assert not matcher.check(speech)['detected']
    assert matcher.check(speech+b'\0\0'*6400)['detected']
    assert matcher.check(b'\0\0'*16000+speech,require_silence=False)['detected']


def test_quiet_syllables_with_brief_gaps_are_detected_but_background_is_not():
    matcher = SoundResponseMatcher()
    background = b'\x32\x00'*16000
    phrase = (b'\xfa\x00'*1280+b'\x32\x00'*640)*5
    assert matcher.check(background+phrase+background,require_silence=False)['detected']
    assert not matcher.check(background*3,require_silence=False)['detected']
    assert not matcher.check(background+b'\xfa\x00'*160+background,require_silence=False)['detected']


def test_response_quieter_than_500_is_detected_over_moderate_room_noise():
    import numpy as np
    rng=np.random.default_rng(25)
    rate=16000
    pcm=rng.normal(0,175,rate*5)
    t=np.arange(rate)/rate
    pcm[2*rate:3*rate]+=470*np.sin(2*np.pi*440*t)
    result=SoundResponseMatcher().check(pcm.astype('<i2').tobytes(),require_silence=False)
    assert result['detected'] and 200<result['threshold']<400
    assert not SoundResponseMatcher().check(rng.normal(0,175,rate*5).astype('<i2').tobytes(),require_silence=False)['detected']


def test_loud_steady_background_cannot_pass_just_because_it_exceeds_500():
    assert not SoundResponseMatcher().check(b'\xe8\x03'*16000,require_silence=False)['detected']


@pytest.mark.parametrize('output,input_name,transport,backend,allowed',[
    ('Jabra Speak2 55 MS','Jabra Speak2 55 MS','coreaudio_device_type_usb','complete_pcm',True),
    ('Jabra Speak2 55 MS','Jabra Speak2 55 MS','coreaudio_device_type_bluetooth','complete_pcm',False),
    ('Lumi Assistant Speaker - CC:EA','Jabra Speak2 55 MS','coreaudio_device_type_usb','complete_pcm',False),
    ('Jabra Speak2 55 MS','Other microphone','coreaudio_device_type_usb','complete_pcm',False),
    ('Jabra Speak2 55 MS','Jabra Speak2 55 MS','unknown','complete_pcm',False),
    ('Jabra Speak2 55 MS','Jabra Speak2 55 MS','coreaudio_device_type_usb','legacy',False),
])
def test_usb_drain_fallback_is_narrowly_scoped(tmp_path,monkeypatch,output,input_name,transport,backend,allowed):
    from speaker_e2e_ai_test.playback_alignment import AlignmentError
    source=tmp_path/'source.wav';response=tmp_path/'mic.wav'
    for path in [source,response]:
        with wave.open(str(path),'wb') as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000)
            w.writeframes(b'\0\0'*24000+b'\xe8\x03'*8000+b'\0\0'*16000)
    runner.atomic_json(response.with_suffix('.capture.json'),dict(source_audio=str(source),
        playback_seconds=1.,playback_end_recording_seconds=1.,output_device_name=output,
        input_device_name=input_name,output_transport=transport,playback_backend=backend))
    def no_source(*args):raise AlignmentError('source suppressed')
    monkeypatch.setattr(runner,'acoustic_playback_end',no_source)
    monkeypatch.setattr(runner,'prepare_playback',lambda *a:source)
    if not allowed:
        with pytest.raises(AlignmentError):runner.evaluate_sound_recording(response,SoundResponseMatcher(),'wakeup')
    else:
        result=runner.evaluate_sound_recording(response,SoundResponseMatcher(),'wakeup')
        assert result['status']=='PASS' and result['alignment_method']=='jabra_usb_pcm_drain_fallback_v1'
        assert result['alignment_warning']=='source suppressed'
        assert result['latency_method']=='usb_pcm_drain_sound_onset_estimate'
