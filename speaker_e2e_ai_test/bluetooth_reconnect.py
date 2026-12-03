"""Reconnect an already paired macOS Bluetooth audio device, without unpairing it."""
import argparse
import json
import shutil
import subprocess
import time

DEFAULT_DEVICE = 'Lumi Assistant Speaker - CC:EA'


def run(args, timeout=10):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=timeout).stdout.strip()


def available(switch, name):
    return any(line.strip().casefold() == name.casefold()
               for line in run([switch, '-a', '-t', 'output']).splitlines())


def ensure_connected(name=DEFAULT_DEVICE, attempts=3):
    """Return True if recovery was needed. Never disconnect or cycle Bluetooth power."""
    switch = shutil.which('SwitchAudioSource')
    if not switch:
        raise RuntimeError('Cần SwitchAudioSource: brew install switchaudio-osx')
    blue = shutil.which('blueutil')
    if not blue:
        if available(switch, name):
            return False
        raise RuntimeError('Mất loa Bluetooth; cần cài: brew install blueutil')
    if run([blue, '--power']) != '1':
        run([blue, '--power', '1'])
    devices = json.loads(run([blue, '--paired', '--format', 'json']))
    matches = [d for d in devices if d.get('name', '').casefold() == name.casefold()]
    if len(matches) != 1:
        raise RuntimeError(f'Không tìm thấy duy nhất loa đã ghép đôi: {name}. Hãy pair trong Bluetooth Settings.')
    address = matches[0]['address']
    if run([blue, '--is-connected', address]) == '1' and available(switch, name):
        return False
    last_error = ''
    for attempt in range(attempts):
        print(f'  [Bluetooth] Kết nối lại {name} ({attempt+1}/{attempts})...', flush=True)
        try:
            if run([blue, '--power']) != '1':
                run([blue, '--power', '1'])
            if run([blue, '--is-connected', address]) != '1':
                run([blue, '--connect', address], timeout=20)
            # Connection can precede availability of the CoreAudio output route.
            for _ in range(10):
                if run([blue, '--is-connected', address]) == '1' and available(switch, name):
                    run([switch, '-s', name, '-t', 'output'])
                    if run([switch, '-c', '-t', 'output']).casefold() == name.casefold():
                        print('  [Bluetooth] Đã kết nối và xác minh đúng loa phát.', flush=True)
                        return True
                time.sleep(1)
        except (subprocess.SubprocessError, OSError) as exc:
            last_error = str(exc)
        if attempt+1 < attempts:
            time.sleep(2)
    raise RuntimeError(f'Không kết nối lại được {name} sau {attempts} lần. {last_error}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name', default=DEFAULT_DEVICE)
    parser.add_argument('--watch', action='store_true', help='Theo dõi liên tục; Ctrl+C để dừng')
    parser.add_argument('--interval', type=float, default=5.)
    args = parser.parse_args()
    if not 1 <= args.interval <= 60:
        parser.error('--interval phải từ 1 đến 60 giây')
    try:
        while True:
            try:
                recovered = ensure_connected(args.name)
                if not args.watch:
                    print('Đã reconnect.' if recovered else 'Loa đang kết nối và sẵn sàng.')
                    return
            except (RuntimeError, subprocess.SubprocessError, OSError, ValueError) as exc:
                if not args.watch:
                    parser.exit(1, str(exc)+'\n')
                print(f'[Bluetooth] {exc}', flush=True)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print('\nĐã dừng theo dõi Bluetooth.')


if __name__ == '__main__':
    main()
