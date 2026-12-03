"""Resumable folder-based wakeup tests using the existing local audio adapter."""
from __future__ import annotations

import argparse
import csv
import html
import json
import math
import os
import hashlib
import shutil
import subprocess
import sys
import time
import uuid
import wave
from datetime import datetime
from pathlib import Path

from .config import load_config
from .e2e_evaluator import build_e2e_evaluator
from .e2e_models import E2EPlaybackResult, E2ETestCase
from .e2e_speaker_client import LocalPlaybackE2ESpeakerClient, build_e2e_speaker_client, _pcm16_rms

FIELDS = ['sequence', 'audio_file', 'attempt', 'repeat', 'distance_m', 'test_environment', 'next_test_delay_seconds', 'evaluation_version', 'status', 'weather_status', 'assistant_response_detected', 'assistant_response_seconds', 'chime_seconds',
          'weather_audio_file', 'weather_response_audio_path', 'weather_seconds', 'goodbye_seconds', 'goodbye_audio_file', 'goodbye_response_audio_path', 'transcript', 'reason', 'response_audio_path', 'tested_at']


def load_local_credentials():
    """Read the project-local key; an existing environment value takes priority."""
    path = Path(__file__).resolve().parent.parent / '.env'
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        name, separator, value = line.strip().partition('=')
        if separator and name == 'GEMINI_API_KEY':
            os.environ.setdefault(name, value.strip().strip('\"\''))


def atomic_json(path, value):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as output:
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.flush()
        os.fsync(output.fileno())
    tmp.replace(path)


def classify(data, chime_timeout, goodbye_timeout):
    chime, goodbye = data.get('chime_seconds'), data.get('goodbye_seconds')
    valid = (type(chime) in (int, float) and type(goodbye) in (int, float)
             and math.isfinite(chime) and math.isfinite(goodbye)
             and 0 <= chime <= chime_timeout and chime < goodbye <= chime + goodbye_timeout)
    return 'PASS' if valid and data.get('is_correct') is True else 'FAIL'


def prepare_playback(audio, cache_dir, preroll):
    if preroll <= 0:
        return audio
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise RuntimeError('Cần ffmpeg để chuẩn bị audio PCM có đoạn đệm mở loa.')
    cache_dir.mkdir(parents=True, exist_ok=True)
    identity = f'{audio.resolve()}:{audio.stat().st_mtime_ns}:{preroll}'
    prepared = cache_dir / (hashlib.sha256(identity.encode()).hexdigest()[:16] + '.wav')
    if not prepared.exists():
        subprocess.run([ffmpeg, '-v', 'error', '-y', '-i', str(audio),
                        '-af', f'adelay={int(preroll * 1000)}:all=1', '-ar', '48000',
                        '-ac', '1', '-c:a', 'pcm_s16le', str(prepared)],
                       check=True, capture_output=True, timeout=30)
    return prepared


def open_microphone_with_recovery(client):
    import sounddevice as sd
    for attempt in range(3):
        try:
            device, _ = client._resolve_input_device()
            return client._open_microphone_stream(device=device, start=True)
        except sd.PortAudioError:
            if attempt == 2:
                raise
            print(f'  [MIC] Lỗi thiết bị; khởi tạo lại PortAudio và thử lại ({attempt + 1}/2)...', flush=True)
            # Called before playback starts, with no active stream in this runner.
            sd._terminate()
            time.sleep(.5)
            sd._initialize()
            client._resolved_input_device = None
            target = client.microphone_device
            if isinstance(target, str) and target:
                matches = [(i, d['name']) for i, d in enumerate(sd.query_devices())
                           if d['max_input_channels'] > 0 and target.casefold() in d['name'].casefold()]
                if len(matches) != 1:
                    raise RuntimeError(f'Microphone cấu hình không còn khả dụng hoặc không duy nhất: {target}')
                client._resolved_input_device = matches[0]


def capture(client, audio, destination, seconds, *, stop_on_silence=False, silence_stop_seconds=0.4, minimum_response_seconds=0.,
            playback_preroll_seconds=None, playback_warmup_seconds=1.5, calibrate=True):
    """Start mic before playback; discard only frames before playback starts.

    The complete window is kept, including silence between chime and goodbye.
    """
    client._select_output_device()
    played_audio = prepare_playback(audio, destination.parent.parent / 'prepared_audio',
                                    getattr(client, 'playback_preroll_seconds', 0.)
                                    if playback_preroll_seconds is None else playback_preroll_seconds)
    stream = open_microphone_with_recovery(client)
    process = None
    frames = []
    try:
        threshold = client.microphone_speech_threshold
        if stop_on_silence and calibrate:
            threshold = max(threshold, int(client._calibrate_noise(stream) * 1.8) + 60)
        elif not calibrate:
            threshold = getattr(client, '_last_capture_threshold', threshold)
        client._last_capture_threshold = threshold
        response_seen = False
        silence = 0.0
        print(f'  [PLAY] {audio.name} — {audio.resolve()}', flush=True)
        if getattr(client, 'complete_pcm_playback', False):
            process = subprocess.Popen([sys.executable, '-m', 'speaker_e2e_ai_test.audio_player',
                '--audio', str(played_audio), '--device', client.output_device_name,
                '--warmup-seconds', str(playback_warmup_seconds)])
        else:
            process = client._start_playback_async(played_audio)
        if process is None:
            raise RuntimeError('Wakeup runner cần playback_command chạy đồng bộ qua subprocess (vd. afplay).')
        started = time.monotonic()
        finished = None
        chunk_size = max(1, int(client.microphone_sample_rate * .05))
        while True:
            chunk, overflow = stream.read(chunk_size)
            if overflow:
                raise RuntimeError('Microphone overflow; không thể chấm bản thu bị mất dữ liệu.')
            frames.append(bytes(chunk))
            now = time.monotonic()
            if process.poll() is not None:
                if process.returncode:
                    raise RuntimeError(f'Playback lỗi: {process.returncode}')
                if finished is None:
                    finished = now
                if stop_on_silence:
                    if _pcm16_rms(bytes(chunk)) >= threshold:
                        response_seen = True
                        silence = 0.0
                    elif response_seen:
                        silence += len(chunk) / (2 * client.microphone_channels * client.microphone_sample_rate)
                        if silence >= silence_stop_seconds and now - finished >= minimum_response_seconds:
                            print('  [MIC] Đã thu âm phản hồi và khoảng lặng; chuyển bước tiếp theo.', flush=True)
                            break
                if now - finished >= seconds:
                    break
            elif now - started > client.timeout_seconds:
                raise RuntimeError('Playback timeout')
    finally:
        try:
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
        finally:
            try:
                stream.stop()
            finally:
                stream.close()
    with wave.open(str(destination), 'wb') as output:
        output.setnchannels(client.microphone_channels)
        output.setsampwidth(2)
        output.setframerate(client.microphone_sample_rate)
        output.writeframes(b''.join(frames))
    atomic_json(destination.with_suffix('.capture.json'), dict(
        playback_seconds=finished - started, response_detected=response_seen,
        playback_backend='complete_pcm' if getattr(client, 'complete_pcm_playback', False) else 'legacy',
        source_audio=str(audio), played_audio=str(played_audio), threshold=threshold,
        playback_warmup_seconds=playback_warmup_seconds))
    return finished - started


def judge_phase(evaluator, audio, response, duration, phase, timeout):
    case = E2ETestCase(test_case_id=response.stem, audio_file=str(audio),
        utterance_text='Wakeup word' if phase == 'wakeup_chime' else 'Tạm biệt',
        test_type=phase, expected_result='Tiếng tinh' if phase == 'wakeup_chime' else 'Lời tạm biệt',
        notes=f'Audio máy tính phát kết thúc tại giây {duration:.3f}. Chỉ chấm phản hồi của loa trợ lý sau đó, trong {timeout}s.')
    playback = E2EPlaybackResult(playback_started_at='', response_started_at=None,
        latency_ms=None, response_audio_path=str(response), response_text='', actual_result='')
    data = evaluator._call_gemini_audio(case, playback, {})
    atomic_json(response.with_suffix('.json'), data)
    key = 'chime_seconds' if phase == 'wakeup_chime' else 'goodbye_seconds'
    value = data.get(key)
    offset = value - duration if type(value) in (int, float) else None
    valid = (offset is not None and math.isfinite(offset) and (-0.25 if phase == 'wakeup_chime' else 0) <= offset <= timeout
             and data.get('is_correct') is True)
    return valid, offset, data


def run_cycle(client, evaluator, audio, response, goodbye_audio, chime_timeout, goodbye_timeout):
    duration = capture(client, audio, response, chime_timeout, stop_on_silence=True)
    # Do not block the live speaker turn on a network/AI request.
    # The RMS trigger only controls timing; Gemini must still confirm the actual chime.
    goodbye_response = response.with_name(response.stem + '_goodbye.wav')
    print(f'  Phát {goodbye_audio.name} để kết thúc lượt; chưa chờ AI.', flush=True)
    bye_duration = capture(client, goodbye_audio, goodbye_response, goodbye_timeout)
    print('  Đang chấm tiếng tinh và phản hồi tạm biệt...', flush=True)
    chime_ok, chime, wake = judge_phase(evaluator, audio, response, duration, 'wakeup_chime', chime_timeout)
    bye_ok, goodbye, bye = judge_phase(evaluator, goodbye_audio, goodbye_response, bye_duration,
                                      'wakeup_goodbye', goodbye_timeout)
    return dict(status='PASS' if chime_ok and bye_ok else 'FAIL', chime_seconds=chime,
        goodbye_seconds=goodbye, goodbye_audio_file=str(goodbye_audio),
        goodbye_response_audio_path=str(goodbye_response),
        transcript=' | '.join(str(d.get('transcript', '')) for d in (wake, bye)),
        reason=f'Tiếng tinh: {"PASS" if chime_ok else "FAIL"}; tạm biệt: {"PASS" if bye_ok else "FAIL"}. '
               + ' | '.join(str(d.get('reason', '')) for d in (wake, bye)))


def merge_recordings(paths, destination):
    payload = []
    settings = None
    offsets = []
    frames = 0
    for path in paths:
        with wave.open(str(path)) as source:
            current = (source.getnchannels(), source.getsampwidth(), source.getframerate())
            if settings is not None and settings != current:
                raise ValueError('Các bản thu phải có cùng định dạng PCM.')
            settings = current
            offsets.append(frames / source.getframerate())
            payload.append(source.readframes(source.getnframes()))
            frames += source.getnframes()
    with wave.open(str(destination), 'wb') as output:
        output.setnchannels(settings[0])
        output.setsampwidth(settings[1])
        output.setframerate(settings[2])
        output.writeframes(b''.join(payload))
    return offsets


def crop_reply(source, destination, playback_seconds, preroll=0.):
    start = max(0., playback_seconds - preroll)
    with wave.open(str(source), 'rb') as audio:
        params = audio.getparams()
        audio.setpos(min(audio.getnframes(), int(start * audio.getframerate())))
        payload = audio.readframes(audio.getnframes())
    with wave.open(str(destination), 'wb') as output:
        output.setparams(params)
        output.writeframes(payload)
    return start


def run_weather_cycle(client, evaluator, audio, response, weather_audio, goodbye_audio,
                      chime_timeout, weather_timeout, goodbye_timeout):
    # Prepare the weather WAV before wakeup so conversion does not consume the live turn.
    if getattr(client, 'complete_pcm_playback', False):
        prepare_playback(weather_audio, response.parent.parent / 'prepared_audio', .05)
    wake_duration = capture(client, audio, response, chime_timeout, stop_on_silence=True,
                            silence_stop_seconds=.1)
    metadata = json.loads(response.with_suffix('.capture.json').read_text())
    weather_response = response.with_name(response.stem + '_weather.wav')
    goodbye_response = response.with_name(response.stem + '_goodbye.wav')
    if not metadata['response_detected']:
        print('  Không bắt được âm báo sau wakeup; bỏ qua câu hỏi thời tiết.', flush=True)
        capture(client, goodbye_audio, goodbye_response, goodbye_timeout)
        return dict(status='FAIL', reason='Không phát hiện âm báo sau wakeup trong thời hạn; chưa hỏi thời tiết.',
                    goodbye_audio_file=str(goodbye_audio), goodbye_response_audio_path=str(goodbye_response))
    weather_duration = capture(client, weather_audio, weather_response, weather_timeout,
                               stop_on_silence=True, silence_stop_seconds=1.2, minimum_response_seconds=2.,
                               playback_preroll_seconds=.05, playback_warmup_seconds=.05, calibrate=False)
    # End the turn promptly after the answer, without waiting for the network evaluator.
    capture(client, goodbye_audio, goodbye_response, goodbye_timeout)
    result = evaluate_weather_recordings(evaluator, audio, response, wake_duration, weather_audio,
                                         weather_response, weather_duration, chime_timeout, weather_timeout)
    result.update(goodbye_audio_file=str(goodbye_audio), goodbye_response_audio_path=str(goodbye_response))
    return result


def evaluate_weather_recordings(evaluator, audio, response, wake_duration, weather_audio,
                                weather_response, weather_duration, chime_timeout, weather_timeout):
    combined = response.with_name(response.stem + '_evaluation.wav')
    wake_reply = response.with_name(response.stem + '_wake_reply.wav')
    weather_reply = response.with_name(response.stem + '_weather_reply.wav')
    wake_start = crop_reply(response, wake_reply, wake_duration, preroll=.25)
    weather_start = crop_reply(weather_response, weather_reply, weather_duration)
    offsets = merge_recordings([wake_reply, weather_reply], combined)
    wake_end = wake_duration - wake_start
    weather_end = weather_duration - weather_start
    case = E2ETestCase(test_case_id=response.stem, audio_file=str(audio),
        utterance_text='Đánh thức loa rồi hỏi thời tiết', test_type='wakeup_weather',
        expected_result='PASS khi có tiếng tinh hoặc bất kỳ lời trả lời nào của loa trợ lý; không kiểm tra nội dung.',
        notes=(f'Bản thu đã cắt bỏ các câu lệnh máy phát. Pha âm báo: 0 đến {offsets[1]:.3f}s; wakeup kết thúc {wake_end:.3f}s. '
               f'Pha hỏi thời tiết bắt đầu {offsets[1]:.3f}s; câu hỏi máy phát kết thúc '
               f'{offsets[1] + weather_end:.3f}s. Chỉ tính lời trợ lý sau câu hỏi, '
               f'trong {weather_timeout}s. Tiếng tinh trong {chime_timeout}s sau wakeup.'))
    playback = E2EPlaybackResult(playback_started_at='', response_started_at=None, latency_ms=None,
        response_audio_path=str(combined), response_text='', actual_result='')
    print('  [AI] Chấm wakeup: có tiếng tinh HOẶC có lời trả lời của trợ lý là PASS; không chấm nội dung.', flush=True)
    data = evaluator._call_gemini_audio(case, playback, {})
    atomic_json(combined.with_suffix('.json'), data)
    chime, weather = data.get('chime_seconds'), data.get('weather_seconds')
    chime_offset = chime - wake_end if type(chime) in (int, float) else None
    weather_offset = weather - offsets[1] - weather_end if type(weather) in (int, float) else None
    chime_ok = chime_offset is not None and math.isfinite(chime_offset) and -0.25 <= chime_offset <= chime_timeout and chime < offsets[1] and data.get('chime_detected') is True
    weather_ok = (weather_offset is not None and math.isfinite(weather_offset)
                  and 0 <= weather_offset <= weather_timeout and data.get('weather_response_detected') is True)
    speech = data.get('assistant_response_seconds')
    speech_valid = (type(speech) in (int, float) and math.isfinite(speech)
                    and data.get('assistant_response_detected') is True)
    # Replies in either response phase prove the assistant woke up. Content is irrelevant.
    speech_ok = bool(speech_valid and (
        (max(0., wake_end - .25) <= speech < offsets[1] and speech - wake_end <= chime_timeout)
        or (offsets[1] + weather_end <= speech <= offsets[1] + weather_end + weather_timeout)))
    success = chime_ok or speech_ok or weather_ok
    if chime_ok:
        reason = f'Đã xác nhận tiếng tinh sau wakeup (mốc: {chime_offset:.3f}s).'
    elif speech_ok:
        reason = 'Đã xác nhận lời trả lời của loa trợ lý (ví dụ: dạ em đây, có em); không kiểm tra nội dung.'
    elif weather_ok:
        reason = 'Đã xác nhận loa trợ lý trả lời sau câu hỏi; đủ điều kiện wakeup PASS.'
    else:
        reason = 'Chưa xác nhận tiếng tinh hoặc lời trả lời của loa trợ lý.'
    return dict(evaluation_version='any_assistant_response_v6', status='PASS' if success else 'FAIL',
        assistant_response_detected=speech_ok or weather_ok,
        assistant_response_seconds=speech if speech_ok else (weather if weather_ok else None),
        weather_status='DETECTED' if weather_ok else 'NOT_CONFIRMED',
        chime_seconds=chime_offset, weather_seconds=weather_offset, weather_audio_file=str(weather_audio),
        weather_response_audio_path=str(weather_response), transcript=str(data.get('transcript', '')),
        reason=reason)


WAKEUP_RESPONSE = 'Dạ em nghe rồi, anh chị cần em hỗ trợ điều gì ạ'
WAKEUP_VERSION = 'wakeup_expected_response_v7'


def evaluate_wakeup_recording(evaluator, audio, response, duration, timeout):
    reply = response.with_name(response.stem + '_wake_reply.wav')
    crop_reply(response, reply, duration)
    case = E2ETestCase(test_case_id=response.stem, audio_file=str(audio),
        utterance_text='Wakeup word', test_type='wakeup_response',
        expected_result=WAKEUP_RESPONSE,
        notes=f'Đã cắt bỏ audio wakeup. Chỉ chấm lời loa trợ lý trong {timeout}s sau playback.')
    playback = E2EPlaybackResult(playback_started_at='', response_started_at=None,
        latency_ms=None, response_audio_path=str(reply), response_text='', actual_result='')
    data = evaluator._call_gemini_audio(case, playback, {})
    atomic_json(reply.with_suffix('.json'), data)
    timestamp = data.get('assistant_response_seconds')
    confirmed = (data.get('is_correct') is True
        and data.get('assistant_response_detected') is True
        and type(timestamp) in (int, float) and math.isfinite(timestamp)
        and 0 <= timestamp <= timeout)
    return dict(evaluation_version=WAKEUP_VERSION, status='PASS' if confirmed else 'FAIL',
        assistant_response_detected=confirmed,
        assistant_response_seconds=timestamp,
        transcript=str(data.get('transcript', '')),
        reason=('Đã nghe đúng câu xác nhận: ' + WAKEUP_RESPONSE if confirmed
                else 'Không nghe được loa nói đầy đủ câu: ' + WAKEUP_RESPONSE + '. ') + str(data.get('reason', '')))


def run_wakeup_cycle(client, evaluator, audio, response, timeout):
    # Keep listening through a short chime and pauses within the spoken response.
    duration = capture(client, audio, response, timeout, stop_on_silence=True,
                       silence_stop_seconds=1.2, minimum_response_seconds=4.)
    return evaluate_wakeup_recording(evaluator, audio, response, duration, timeout)


def set_test_environment(state, description=None):
    saved = state.get('test_environment') or 'Chưa cung cấp'
    if description is not None:
        description = description.strip()
        if not description:
            raise ValueError('--environment không được để trống.')
        if saved != 'Chưa cung cấp' and saved != description:
            raise ValueError('Môi trường khác môi trường đã lưu; hãy tạo phiên test mới.')
        saved = description
    state['test_environment'] = saved
    for row in state['results']:
        if not row.get('test_environment') or row['test_environment'] == 'Chưa cung cấp':
            row['test_environment'] = saved


def export_report(run_dir, state):
    environment = state.get('test_environment') or 'Chưa cung cấp'
    rows = []
    for original in state['results']:
        row = dict(original)
        row.setdefault('test_environment', environment)
        if row.get('infrastructure_error') or row.get('reason', '').startswith('PortAudioError:'):
            row['status'] = 'ERROR'
            row.setdefault('error_kind', 'audio' if row.get('reason', '').startswith('PortAudioError:') else 'evaluation')
        rows.append(row)
    with (run_dir / 'report.csv').open('w', encoding='utf-8-sig', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows({key: row.get(key, '') for key in FIELDS} for row in rows)
    total = len(rows)
    passed = sum(row['status'] == 'PASS' for row in rows)
    failed = sum(row['status'] == 'FAIL' for row in rows)
    errors = total - passed - failed
    error_rate = errors / total * 100 if total else 0
    fail_rate = failed / total * 100 if total else 0
    rate = passed / total * 100 if total else 0
    summary = dict(total_tests=total, planned_tests=len(state['files']) * state['repeat'],
                   passed=passed, failed=failed, pass_percent=rate,
                   fail_percent=fail_rate, errors=errors, error_percent=error_rate,
                   evaluated_tests=passed + failed,
                   evaluated_pass_percent=passed / (passed + failed) * 100 if passed + failed else 0,
                   distance_m=state['distance_m'],
                   test_environment=environment,
                   pass_criterion=state.get('pass_criterion', 'Theo tiêu chí đã lưu của phiên'),
                   completed=total == len(state['files']) * state['repeat'] and errors == 0,
                   capture_completed=total == len(state['files']) * state['repeat']
                       and not any(row.get('error_kind') == 'audio' for row in rows),
                   total_attempts=sum(1 + len(row.get('attempt_history', [])) for row in rows),
                   infrastructure_errors=sum(bool(row.get('infrastructure_error')) for row in rows))
    atomic_json(run_dir / 'summary.json', summary)
    table = ''.join('<tr>' + ''.join(f'<td>{html.escape(str(row.get(key, "")))}</td>'
                                    for key in FIELDS) + '</tr>' for row in rows)
    headers = ''.join(f'<th>{"Môi trường test" if key == "test_environment" else key}</th>' for key in FIELDS)
    (run_dir / 'report.html').write_text(f'''<!doctype html><html lang="vi"><meta charset="utf-8">
<title>Báo cáo wakeup</title><style>body{{font:16px system-ui;margin:32px}}table{{border-collapse:collapse}}
th,td{{border:1px solid #ddd;padding:8px}}.chart{{display:flex;width:600px;max-width:100%;height:48px;color:white}}
.pass{{background:#16834b}}.fail{{background:#c33232}}.error{{background:#bd7900}}</style><h1>Báo cáo test wakeup</h1>
<p><strong>Môi trường test:</strong> {html.escape(environment)}</p>
<p><strong>Tiêu chí PASS:</strong> {html.escape(summary["pass_criterion"])}</p>
<p>Khoảng cách: {state['distance_m']} m • Đã test: {total}/{summary['planned_tests']} •
{'Hoàn tất' if summary['completed'] else 'Còn lỗi kỹ thuật / chưa hoàn tất đánh giá'}</p>
<p>PASS: {passed} ({rate:.2f}%) • FAIL: {failed} ({summary['fail_percent']:.2f}%) • ERROR: {errors} ({error_rate:.2f}%)</p>
<p>Tỷ lệ trên tổng lượt đã chạy. ERROR là lỗi thu/phát/API, không phải kết luận loa FAIL.
Trong {passed + failed} lượt đã chấm: tỷ lệ PASS {summary['evaluated_pass_percent']:.2f}%.</p>
<div class="chart" role="img" aria-label="PASS {rate:.2f}%, FAIL {summary['fail_percent']:.2f}%, ERROR {error_rate:.2f}%">
<div class="pass" style="width:{rate}%"></div><div class="fail" style="width:{summary['fail_percent']}%"></div><div class="error" style="width:{error_rate}%"></div></div>
<p>Xanh: PASS • Đỏ: FAIL • Cam: ERROR</p><div style="overflow:auto"><table><tr>{headers}</tr>{table}</table></div></html>''', encoding='utf-8')


def run(args):
    if getattr(args, 'rejudge', False) and not args.resume:
        raise ValueError('--rejudge cần --resume để chấm bản thu đã lưu.')
    load_local_credentials()
    if args.resume:
        run_dir = Path(args.resume).resolve()
        state = json.loads((run_dir / 'state.json').read_text(encoding='utf-8'))
        if any(value is not None for value in (args.folder, args.repeat, args.distance)):
            raise ValueError('--resume sử dụng folder, số vòng và khoảng cách đã lưu; không truyền lại các tham số này.')
    else:
        if args.folder is None or args.distance is None:
            raise ValueError('Lượt mới cần --folder và --distance (mét).')
        files = sorted(str(p.resolve()) for p in Path(args.folder).iterdir()
                       if p.is_file() and p.suffix.lower() in {'.wav', '.mp3', '.m4a', '.flac', '.aiff', '.aac'})
        if not files:
            raise ValueError('Folder không chứa file audio được hỗ trợ.')
        state = dict(files=files, repeat=args.repeat or 1, distance_m=args.distance,
                     config=load_config(args.config), chime_timeout=args.chime_timeout,
                     goodbye_timeout=args.goodbye_timeout, results=[])
        state.update(pass_criterion=WAKEUP_RESPONSE, mode='wakeup_response',
                     playback_preroll_seconds=0.7, timing='wakeup_response_then_ai_then_wait_3s')
        run_dir = Path(args.output).resolve() / (datetime.now().strftime('wakeup-%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:6])
        run_dir.mkdir(parents=True)
        atomic_json(run_dir / 'state.json', state)
    print(f'Kết quả: {run_dir}', flush=True)
    # Exclusive lock prevents concurrent resumes from overwriting results.
    lock = run_dir / '.lock'
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RuntimeError(f'Run đang được sử dụng. Nếu tiến trình đã bị kill, xóa {lock} rồi resume.') from exc
    os.close(fd)
    try:
        if args.resume:
            # Read again under the lock in case another process just finished.
            state = json.loads((run_dir / 'state.json').read_text(encoding='utf-8'))
        state['inter_test_delay_min_seconds'] = 3.
        state['inter_test_delay_max_seconds'] = 3.
        if not getattr(args, 'rejudge', False):
            state.update(mode='wakeup_response', pass_criterion=WAKEUP_RESPONSE,
                         timing='wakeup_response_then_ai_then_wait_3s')
            if 'next_test_not_before' in state:
                state['next_test_not_before'] = min(state['next_test_not_before'], time.time() + 3.)
        set_test_environment(state, getattr(args, 'environment', None))
        atomic_json(run_dir / 'state.json', state)
        export_report(run_dir, state)
        retry_indices = [i for i, row in enumerate(state['results'])
                         if row.get('infrastructure_error')
                         or row.get('reason', '').startswith(('RuntimeError: Gemini API HTTP',
                             'TimeoutError:', 'PortAudioError:', "AttributeError: 'list' object"))]
        if len(state['results']) == len(state['files']) * state['repeat'] and not retry_indices and not getattr(args, 'rejudge', False):
            return run_dir
        client = build_e2e_speaker_client(state['config']['speaker'])
        if not isinstance(client, LocalPlaybackE2ESpeakerClient):
            raise ValueError('Wakeup test yêu cầu speaker.protocol=local_playback.')
        client.complete_pcm_playback = True
        client.playback_preroll_seconds = max(.7, state.get('playback_preroll_seconds', 0.))
        evaluator = build_e2e_evaluator(state['config']['evaluator'])
        if not hasattr(evaluator, '_call_gemini_audio'):
            raise ValueError('Wakeup test yêu cầu evaluator.provider=gemini_audio.')
        (run_dir / 'response_audio').mkdir(exist_ok=True)
        if getattr(args, 'rejudge', False):
            if state.get('mode') == 'wakeup_response':
                for row in state['results']:
                    if row.get('evaluation_version') == WAKEUP_VERSION and not row.get('infrastructure_error'):
                        continue
                    source = Path(row['response_audio_path'])
                    meta = json.loads(source.with_suffix('.capture.json').read_text())
                    result = evaluate_wakeup_recording(evaluator, Path(meta['source_audio']), source,
                        meta['playback_seconds'], state['chime_timeout'])
                    row.setdefault('evaluation_history', []).append(
                        {key: value for key, value in row.items() if key != 'evaluation_history'})
                    row.update(result)
                    row.pop('infrastructure_error', None)
                    row.pop('error_kind', None)
                    atomic_json(run_dir / 'state.json', state)
                    export_report(run_dir, state)
                return run_dir
            if state.get('mode') != 'wakeup_weather':
                raise ValueError('--rejudge chỉ áp dụng cho phiên hỏi thời tiết.')
            for row in state['results']:
                if row.get('evaluation_version') == 'any_assistant_response_v6' and not row.get('infrastructure_error'):
                    continue
                source = Path(row['response_audio_path'])
                weather_response = source.with_name(source.stem + '_weather.wav')
                if not weather_response.with_suffix('.capture.json').exists():
                    continue
                wake_meta = json.loads(source.with_suffix('.capture.json').read_text())
                weather_meta = json.loads(weather_response.with_suffix('.capture.json').read_text())
                print(f'[Review {row["sequence"]}] {row["audio_file"]} — chỉ chấm bản thu, không phát lại.', flush=True)
                result = evaluate_weather_recordings(evaluator, Path(wake_meta['source_audio']), source,
                    wake_meta['playback_seconds'], Path(state['weather_audio']), weather_response,
                    weather_meta['playback_seconds'], state['chime_timeout'], state['weather_timeout'])
                row.setdefault('evaluation_history', []).append({key: row.get(key) for key in
                    ('status', 'reason', 'chime_seconds', 'weather_seconds', 'transcript', 'evaluation_version')})
                row.update(result)
                row.pop('infrastructure_error', None)
                atomic_json(run_dir / 'state.json', state)
                export_report(run_dir, state)
                print(f'  {row["status"]}: {row["reason"]}', flush=True)
        if getattr(args, 'rejudge', False):
            return run_dir
        total = len(state['files']) * state['repeat']
        retry_indices = [i for i in retry_indices if state['results'][i].get('infrastructure_error')
                         or state['results'][i].get('reason', '').startswith(('RuntimeError: Gemini API HTTP',
                             'TimeoutError:', 'PortAudioError:', "AttributeError: 'list' object"))]
        work_indices = retry_indices + list(range(len(state['results']), total))
        for position, index in enumerate(work_indices):
            remaining = state.get('next_test_not_before', 0.) - time.time()
            if remaining > 0:
                print(f'  [WAIT] Nghỉ {remaining:.1f} giây trước lượt tiếp theo...', flush=True)
                time.sleep(min(remaining, state['inter_test_delay_max_seconds']))
            state.pop('next_test_not_before', None)
            audio = Path(state['files'][index % len(state['files'])])
            previous = state['results'][index] if index < len(state['results']) else None
            attempt = 1 + len(previous.get('attempt_history', [])) + 1 if previous else 1
            suffix = f'_attempt{attempt}' if attempt > 1 else ''
            response = run_dir / 'response_audio' / f'{index + 1:06d}{suffix}.wav'
            print(f'[{index + 1}/{total}] {audio.name} — {state["distance_m"]} m', flush=True)
            row = dict(sequence=index + 1, audio_file=audio.name, attempt=attempt, repeat=index // len(state['files']) + 1,
                       distance_m=state['distance_m'], test_environment=state['test_environment'],
                       status='FAIL', tested_at=datetime.now().isoformat(),
                       response_audio_path=str(response))
            try:
                if state.get('mode') == 'wakeup_response':
                    row.update(run_wakeup_cycle(client, evaluator, audio, response, state['chime_timeout']))
                elif state.get('mode') == 'wakeup_weather':
                    row.update(run_weather_cycle(client, evaluator, audio, response, Path(state['weather_audio']),
                        Path(state['goodbye_audio']), state['chime_timeout'], state['weather_timeout'], state['goodbye_timeout']))
                elif state.get('mode') == 'explicit_goodbye':
                    row.update(run_cycle(client, evaluator, audio, response, Path(state['goodbye_audio']),
                                         state['chime_timeout'], state['goodbye_timeout']))
                else:
                    duration = capture(client, audio, response, state['chime_timeout'] + state['goodbye_timeout'])
                    case = E2ETestCase(test_case_id=f'WAKE_{index+1}', audio_file=str(audio),
                        utterance_text='Wakeup word', test_type='wakeup_cycle',
                        expected_result='Tiếng tinh xác nhận đánh thức, sau đó câu tạm biệt.',
                        notes=f'Playback kết thúc tại giây {duration:.3f}. Chime trong {state["chime_timeout"]}s sau playback; tạm biệt trong {state["goodbye_timeout"]}s sau chime.')
                    playback = E2EPlaybackResult(playback_started_at=row['tested_at'], response_started_at=None,
                        latency_ms=None, response_audio_path=str(response), response_text='', actual_result='')
                    data = evaluator._call_gemini_audio(case, playback, {})
                    atomic_json(response.with_suffix('.json'), data)
                    # Gemini reports timestamps relative to beginning of recording.
                    for key in ('chime_seconds', 'goodbye_seconds'):
                        value = data.get(key)
                        row[key] = value - duration if type(value) in (int, float) else None
                    row.update(transcript=data.get('transcript', ''), reason=data.get('reason', ''))
                    row['status'] = classify({**row, 'is_correct': data.get('is_correct')},
                                             state['chime_timeout'], state['goodbye_timeout'])
                    if row['status'] == 'FAIL':
                        row['reason'] = 'Không xác nhận đủ tiếng tinh → tạm biệt trong thời hạn. ' + row['reason']
            except Exception as exc:
                row['reason'] = f'{type(exc).__name__}: {exc}'
                row['status'] = 'ERROR'
                row['infrastructure_error'] = True
                row['error_kind'] = ('evaluation' if 'Gemini' in str(exc)
                    or isinstance(exc, TimeoutError) or "'list' object" in str(exc) else 'audio')
            if previous:
                row['attempt_history'] = previous.get('attempt_history', []) + [
                    {key: value for key, value in previous.items() if key != 'attempt_history'}]
                state['results'][index] = row
            else:
                state['results'].append(row)
            if position + 1 < len(work_indices) and row.get('error_kind') != 'audio':
                delay = 3.
                row['next_test_delay_seconds'] = round(delay, 3)
                state['next_test_not_before'] = time.time() + delay
            atomic_json(run_dir / 'state.json', state)
            export_report(run_dir, state)
            print(f'  {row["status"]}: {row["reason"]}', flush=True)
            if row.get('error_kind') == 'audio':
                print('  Dừng phiên do lỗi thu/phát kéo dài; tiến độ đã lưu. Kiểm tra thiết bị rồi --resume.', flush=True)
                break
    except KeyboardInterrupt:
        print('\nĐã dừng. Lượt chưa hoàn tất sẽ được thực hiện lại khi resume.', flush=True)
    finally:
        try:
            export_report(run_dir, state)
        finally:
            lock.unlink(missing_ok=True)
    return run_dir


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError('Giá trị phải lớn hơn 0 và hữu hạn.')
    return number


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('Số vòng phải lớn hơn 0.')
    return number


def main():
    parser = argparse.ArgumentParser(description='Test folder wakeup, lưu tiến độ và báo cáo PASS/FAIL.')
    parser.add_argument('--config', default='configs/config.wakeup.json')
    parser.add_argument('--folder')
    parser.add_argument('--repeat', type=positive_int)
    parser.add_argument('--distance', type=positive, help='Khoảng cách test, đơn vị mét')
    parser.add_argument('--environment', help='Mô tả môi trường test, ví dụ: phòng kín, yên tĩnh, bật điều hòa')
    parser.add_argument('--resume', help='Thư mục kết quả cần chạy tiếp')
    parser.add_argument('--output', default='data/runs')
    parser.add_argument('--chime-timeout', type=positive, default=8.)
    parser.add_argument('--goodbye-timeout', type=positive, default=2., help='Thời hạn phản hồi sau audio tạm biệt')
    parser.add_argument('--goodbye-audio', default='data/audio/byebye/byebye.mp3')
    parser.add_argument('--weather-audio', default='data/audio/weather.mp3')
    parser.add_argument('--weather-timeout', type=positive, default=20.)
    parser.add_argument('--rejudge', action='store_true', help='Chấm lại bản thu đã lưu khi resume, không phát lại audio')
    args = parser.parse_args()
    try:
        run(args)
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f'Lỗi: {exc}\n')


if __name__ == '__main__':
    main()
