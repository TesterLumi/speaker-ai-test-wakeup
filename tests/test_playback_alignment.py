import wave
import numpy as np
import pytest

from speaker_e2e_ai_test.playback_alignment import acoustic_playback_end
from speaker_e2e_ai_test.sound_response import SoundResponseMatcher
from speaker_e2e_ai_test import wakeup_runner as runner


def write(path, samples):
    with wave.open(str(path),'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000)
        wav.writeframes(samples.astype('<i2').tobytes())


@pytest.mark.parametrize('reply,expected',[(False,'FAIL'),(True,'PASS')])
def test_late_bluetooth_input_tail_is_not_an_assistant_response(tmp_path, monkeypatch, reply, expected):
    rate=16000
    t=np.arange(rate)/rate
    stimulus=6000*np.sin(2*np.pi*(220*t+800*t*t))
    source=tmp_path/'source.wav';response=tmp_path/'mic.wav'
    write(source,stimulus)
    observed=np.zeros(6*rate)
    # Software says playback ended at 3s, but the acoustic input ends at 3.5s.
    observed[int(2.5*rate):int(3.5*rate)]=stimulus*.6
    if reply:
        observed[4*rate:5*rate]=2000*np.sin(2*np.pi*550*t)
    write(response,observed)
    runner.atomic_json(response.with_suffix('.capture.json'),dict(source_audio=str(source),
        playback_seconds=3.,playback_end_recording_seconds=3.))
    monkeypatch.setattr(runner,'prepare_playback',lambda *a:source)
    result=runner.evaluate_sound_recording(response,SoundResponseMatcher(),'wakeup')
    assert result['status']==expected
    assert result['acoustic_end_seconds']==pytest.approx(3.5,abs=.005)
    assert result['grading_start_seconds']>3.5
    if reply:
        assert result['wakeup_response_latency_ms']==pytest.approx(500,abs=25)


def test_unrelated_recording_is_not_silently_graded(tmp_path):
    rng=np.random.default_rng(4)
    source=tmp_path/'source.wav';mic=tmp_path/'mic.wav'
    write(source,rng.normal(0,2000,16000));write(mic,rng.normal(0,100,64000))
    with pytest.raises(RuntimeError,match='Không xác định chắc'):
        acoustic_playback_end(source,mic)


def test_segment_consensus_recovers_changed_delays_but_not_unrelated_audio():
    from speaker_e2e_ai_test.playback_alignment import segment_consensus
    rng=np.random.default_rng(45)
    reference=rng.normal(0,1000,64000)
    observed=rng.normal(0,20,160000)
    # Two independently matching source segments with small changing route delay.
    for start,offset in [(16000,32000),(24000,32800)]:
        observed[start+offset:start+offset+8000] += reference[start:start+8000]*.4
    result=segment_consensus(reference,observed)
    assert result is not None and result['alignment_segments']>=2
    assert result['acoustic_end_seconds']==pytest.approx(6.05,abs=.01)
    assert segment_consensus(reference,rng.normal(0,100,160000)) is None


def test_band_limited_consensus_handles_uncorrelated_low_frequency_fan(tmp_path):
    rate=16000
    t=np.arange(rate*2)/rate
    speech=1100*np.sin(2*np.pi*(550*t+320*t*t))
    reference=speech+10000*np.sin(2*np.pi*90*t)
    observed=np.zeros(6*rate)
    observed[int(1.25*rate):int(3.25*rate)]=speech*.7
    observed+=7000*np.sin(2*np.pi*115*np.arange(len(observed))/rate)
    source=tmp_path/'fan_mix.wav';mic=tmp_path/'mic.wav'
    write(source,reference);write(mic,observed)
    result=acoustic_playback_end(source,mic)
    assert result['alignment_method']=='microphone_source_band_segment_consensus_v3'
    assert result['alignment_segments']>=2
    assert result['acoustic_end_seconds']==pytest.approx(3.25,abs=.025)


@pytest.mark.parametrize('matches',[2,3])
def test_short_window_requires_three_independent_matching_fragments(tmp_path,matches):
    rng=np.random.default_rng(67)
    reference=rng.normal(0,1000,32000)
    observed=rng.normal(0,6000,96000)
    offset=24000
    for start in [4000,12000,20000][:matches]:
        observed[offset+start:offset+start+4000]=reference[start:start+4000]*.8
    source=tmp_path/'short_voice.wav';mic=tmp_path/'mic.wav'
    write(source,reference);write(mic,observed)
    if matches<3:
        with pytest.raises(RuntimeError,match='Không xác định chắc'):
            acoustic_playback_end(source,mic)
    else:
        result=acoustic_playback_end(source,mic)
        assert result['alignment_method']=='microphone_source_short_segment_consensus_v4'
        assert result['alignment_segments']>=3 and result['alignment_window_seconds']==.25
        assert result['alignment_offset_spread_seconds']<=.06
        assert result['acoustic_end_seconds']==pytest.approx(3.5,abs=.005)
