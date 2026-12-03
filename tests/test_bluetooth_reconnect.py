import json
import subprocess

import pytest

from speaker_e2e_ai_test import bluetooth_reconnect as bt


@pytest.fixture
def environment(monkeypatch):
    monkeypatch.setattr(bt.shutil, 'which', lambda tool: tool)
    monkeypatch.setattr(bt.time, 'sleep', lambda _: None)
    state = dict(connected=False, route=False, connect_calls=0, selected=False, fail=False)
    def run(args, timeout=10):
        option = args[1]
        if option == '--power': return '1'
        if option == '--paired': return json.dumps([dict(name=bt.DEFAULT_DEVICE, address='aa-bb-cc-dd-ee-ff')])
        if option == '--is-connected': return '1' if state['connected'] else '0'
        if option == '--connect':
            state['connect_calls'] += 1
            if state['fail']: raise subprocess.TimeoutExpired(args, timeout)
            state['connected'] = state['route'] = True
            return ''
        if option == '-a': return bt.DEFAULT_DEVICE if state['route'] else 'MacBook Speakers'
        if option == '-s': state['selected'] = True; return ''
        if option == '-c': return bt.DEFAULT_DEVICE
        raise AssertionError(args)
    monkeypatch.setattr(bt, 'run', run)
    return state


def test_connected_does_not_disconnect_or_reconnect(environment):
    environment.update(connected=True, route=True)
    assert bt.ensure_connected() is False
    assert environment['connect_calls'] == 0


def test_reconnects_and_restores_audio_route(environment):
    assert bt.ensure_connected() is True
    assert environment['connect_calls'] == 1 and environment['selected']


def test_failed_reconnect_is_bounded(environment):
    environment['fail'] = True
    with pytest.raises(RuntimeError, match='sau 3 lần'):
        bt.ensure_connected()
    assert environment['connect_calls'] == 3


def test_device_must_be_previously_paired(environment, monkeypatch):
    previous = bt.run
    monkeypatch.setattr(bt, 'run', lambda args, **kw: '[]' if args[1] == '--paired' else previous(args, **kw))
    with pytest.raises(RuntimeError, match='ghép đôi'):
        bt.ensure_connected()
    assert environment['connect_calls'] == 0


def test_waits_for_coreaudio_after_bluetooth_connected(environment, monkeypatch):
    environment['connected'] = True
    calls = []
    def available(*args):
        calls.append(1)
        return len(calls) >= 4
    monkeypatch.setattr(bt, 'available', available)
    assert bt.ensure_connected() is True
    assert environment['connect_calls'] == 0
    assert environment['selected']
