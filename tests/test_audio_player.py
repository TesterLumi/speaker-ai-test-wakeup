import sys
import types
import wave

import pytest

from speaker_e2e_ai_test.audio_player import play


def test_player_writes_every_source_sample_and_drains(tmp_path, monkeypatch):
    source = tmp_path / 'wake.wav'
    payload = b'\x12\x34' * 12345
    with wave.open(str(source), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(payload)
    chunks, events = [], []
    class Stream:
        def __init__(self, **kwargs):
            assert kwargs['device'] == 1
            assert kwargs['latency'] == 'high'
            assert kwargs['blocksize'] == 0
        def __enter__(self):
            return self
        def __exit__(self, *args):
            events.append('close')
        def write(self, chunk):
            chunks.append(chunk)
            return False
        def stop(self):
            events.append('drain')
    monkeypatch.setitem(sys.modules, 'sounddevice', types.SimpleNamespace(
        query_devices=lambda: [{'name': 'Other', 'max_output_channels': 2},
                               {'name': 'Jabra', 'max_output_channels': 2}], RawOutputStream=Stream))
    play(source, 'Jabra', warmup_seconds=1.5)
    assert b''.join(chunks) == bytes(int(16000 * 2 * 1.5)) + payload
    assert len(chunks) == 1  # no Python/disk gaps between 50 ms writes
    assert events == ['drain', 'close']


def test_output_underflow_is_error(tmp_path, monkeypatch):
    source = tmp_path / 'wake.wav'
    with wave.open(str(source), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b'\0\0' * 100)
    class Stream:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def write(self, chunk): return True
    monkeypatch.setitem(sys.modules, 'sounddevice', types.SimpleNamespace(
        query_devices=lambda: [{'name': 'Jabra', 'max_output_channels': 2}], RawOutputStream=Stream))
    with pytest.raises(RuntimeError, match='underflow'):
        play(source, 'Jabra', warmup_seconds=0)
