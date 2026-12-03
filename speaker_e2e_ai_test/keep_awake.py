"""Hold macOS sleep assertions only while a test command is running."""
from contextlib import contextmanager
import os
import shutil
import subprocess
import sys


@contextmanager
def keep_awake():
    if sys.platform != 'darwin':
        yield
        return
    binary = shutil.which('caffeinate')
    if not binary:
        raise RuntimeError('Không tìm thấy caffeinate; chưa thể bảo đảm máy không tự ngủ khi test.')
    # -i prevents idle system sleep, -s also protects system sleep on AC.
    # Deliberately omit -d/-u so display sleep stays enabled. PID watcher also
    # releases assertions if Python is force-killed before the finally block.
    process = subprocess.Popen([binary, '-i', '-s', '-w', str(os.getpid())],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        try:
            process.wait(timeout=.1)
        except subprocess.TimeoutExpired:
            pass
        else:
            raise RuntimeError('caffeinate đã thoát sớm; chưa kích hoạt chống ngủ cho phiên test.')
        print('[POWER] Giữ máy hoạt động khi test; màn hình vẫn được phép tắt.', flush=True)
        yield
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
