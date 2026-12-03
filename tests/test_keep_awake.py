import subprocess

import pytest

from speaker_e2e_ai_test import keep_awake as module


@pytest.mark.parametrize('interrupt',[False,True])
def test_assertions_watch_python_and_are_released_on_exit(monkeypatch,interrupt):
    monkeypatch.setattr(module.sys,'platform','darwin')
    monkeypatch.setattr(module.shutil,'which',lambda _: '/usr/bin/caffeinate')
    commands=[]
    class Process:
        active=True
        def wait(self,timeout):
            if self.active:raise subprocess.TimeoutExpired('caffeinate',timeout)
        def poll(self):return None if self.active else 0
        def terminate(self):self.active=False
    process=Process()
    def popen(command,**kwargs):commands.append(command);return process
    monkeypatch.setattr(module.subprocess,'Popen',popen)
    def execute():
        with module.keep_awake():
            assert process.active
            if interrupt:raise KeyboardInterrupt
    if interrupt:
        with pytest.raises(KeyboardInterrupt):execute()
    else:execute()
    assert not process.active
    assert commands==[['/usr/bin/caffeinate','-i','-s','-w',str(module.os.getpid())]]
    assert '-d' not in commands[0] and '-u' not in commands[0]


def test_non_macos_does_not_spawn_caffeinate(monkeypatch):
    monkeypatch.setattr(module.sys,'platform','win32')
    monkeypatch.setattr(module.subprocess,'Popen',lambda *a,**k:pytest.fail('No macOS process on Windows'))
    with module.keep_awake():pass


def test_missing_caffeinate_is_reported_before_test_starts(monkeypatch):
    monkeypatch.setattr(module.sys,'platform','darwin')
    monkeypatch.setattr(module.shutil,'which',lambda _:None)
    with pytest.raises(RuntimeError,match='caffeinate'):
        with module.keep_awake():pytest.fail('Must not silently run without protection')
