import numpy as np
import pytest

from speaker_e2e_ai_test import voice_matcher as module
from speaker_e2e_ai_test import wakeup_runner as runner


def signal():
    t = np.arange(24000)/16000
    return (3000*np.sin(2*np.pi*(180*t+300*t*t)) * (.6+.4*np.sin(2*np.pi*3*t))).astype(np.float32)


def test_matches_delayed_attenuated_template_but_not_noise(monkeypatch):
    samples = signal()
    monkeypatch.setattr(module, 'decode', lambda _: samples)
    matcher = module.VoiceMatcher('test.mp3')
    # Use trimmed reference with a known leading delay and background noise.
    rng = np.random.default_rng(3)
    observed = np.concatenate([np.zeros(8000), matcher.samples*.5, np.zeros(4000)])
    observed += rng.normal(0, 20, len(observed))
    result = matcher.check(observed.astype('<i2').tobytes())
    assert result['detected']
    assert result['onset_seconds'] == pytest.approx(.5, abs=.04)
    assert not matcher.check(rng.normal(0, 500, 64000).astype('<i2').tobytes())['detected']
    assert not matcher.check(bytes(128000))['detected']


@pytest.mark.parametrize('cleanup_failure', [False, True])
@pytest.mark.parametrize('detected,expected', [(True, ['wake.wav', 'bye.wav']),
                                               (False, ['wake.wav', 'bye.wav'])])
def test_voice_skips_weather_and_grades_only_confirmation(tmp_path, monkeypatch, detected, expected, cleanup_failure):
    from types import SimpleNamespace
    import wave
    prepared = tmp_path/'prepared.wav'
    with wave.open(str(prepared), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(bytes(32032))  # 1.001 seconds
    monkeypatch.setattr(runner, 'prepare_playback', lambda *a: prepared)
    events = []
    matcher = SimpleNamespace(reference='reference.mp3')
    def capture(client, audio, destination, seconds, **kwargs):
        events.append(audio.name)
        if audio.name == 'wake.wav':
            assert kwargs['voice_matcher'] is matcher and seconds == 8
            runner.atomic_json(destination.with_suffix('.capture.json'), dict(
                voice_match=dict(detected=detected, score=.9 if detected else .1,
                                 onset_seconds=.4 if detected else None, transcript='Dạ em nghe rồi' if detected else '',
                                 detector='local_acknowledgement_asr_v1')))
        return 1
    monkeypatch.setattr(runner, 'capture', capture)
    def goodbye(client, audio, cache):
        events.append(audio.name)
        return dict(cleanup_status='ERROR' if cleanup_failure else 'DONE', cleanup_pending=cleanup_failure)
    monkeypatch.setattr(runner, 'play_goodbye', goodbye)
    result = runner.run_voice_cycle(None, matcher, tmp_path/'wake.wav', tmp_path/'response.wav',
        tmp_path/'weather.wav', tmp_path/'bye.wav', 8, 20, 5)
    import json
    saved = json.loads((tmp_path/'response.voice.json').read_text())
    assert saved['transcript'] == ('Dạ em nghe rồi' if detected else '')
    assert saved['status'] == result['status']
    assert saved['cleanup_pending'] == cleanup_failure
    assert events == expected
    assert result['status'] == ('PASS' if detected else 'FAIL')
    assert result['wakeup_response_latency_ms'] == (400 if detected else None)
    assert result['wakeup_start_to_voice_ms'] == (1400 if detected else None)


def test_capture_stops_when_reference_detected(tmp_path, monkeypatch):
    clock = [0.]
    class Stream:
        def read(self, count):
            clock[0] += .05
            return b'\xe8\x03'*count, False
        def stop(self): pass
        def close(self): pass
    class Process:
        returncode = 0
        def poll(self): return 0
    class Matcher:
        checks = 0
        def check(self, pcm, rate, channels):
            self.checks += 1
            return dict(detected=self.checks >= 3, score=.95, onset_seconds=.1)
    client = runner.LocalPlaybackE2ESpeakerClient()
    monkeypatch.setattr(client, '_select_output_device', lambda: None)
    monkeypatch.setattr(client, '_start_playback_async', lambda _: Process())
    monkeypatch.setattr(runner, 'open_microphone_with_recovery', lambda _: Stream())
    monkeypatch.setattr(runner.time, 'monotonic', lambda: clock[0])
    matcher = Matcher()
    destination = tmp_path/'response.wav'
    runner.capture(client, tmp_path/'wake.wav', destination, 8, voice_matcher=matcher, calibrate=False)
    import json
    saved = json.loads(destination.with_suffix('.capture.json').read_text())
    assert saved['voice_match']['detected']
    assert .4 <= clock[0] < 1
    assert matcher.checks == 3
