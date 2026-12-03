"""Resumable folder-based wakeup tests using the existing local audio adapter."""
from __future__ import annotations

import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import html
import json
import math
import os
import random
import hashlib
import shutil
import subprocess
import sys
import time
import uuid
import wave
from datetime import datetime
from pathlib import Path

from .local_audio_check import check_recording
from .playback_alignment import acoustic_playback_end, AlignmentError
from .config import load_config
from .e2e_evaluator import build_e2e_evaluator
from .e2e_models import E2EPlaybackResult, E2ETestCase
from .e2e_speaker_client import LocalPlaybackE2ESpeakerClient, build_e2e_speaker_client, _pcm16_rms

FIELDS = ['output_transport', 'alignment_warning', 'output_device_name', 'alignment_window_seconds', 'alignment_segments', 'alignment_offset_spread_seconds', 'alignment_filter', 'alignment_method', 'alignment_score', 'acoustic_end_seconds', 'grading_start_seconds', 'response_threshold', 'response_min_active_seconds', 'noise_source_checked', 'noise_observation_scope', 'cleanup_status', 'cleanup_backend', 'cleanup_error', 'confirmation_detector', 'voice_test_detected', 'voice_match_score', 'voice_reference', 'wakeup_start_to_voice_ms', 'test_type', 'wakeup_response_latency_ms', 'latency_method', 'monitored_seconds', 'sequence', 'audio_file', 'attempt', 'repeat', 'distance_m', 'test_environment', 'next_test_delay_seconds', 'evaluation_version', 'status', 'response_phase', 'weather_status', 'assistant_response_detected', 'assistant_response_seconds', 'chime_seconds',
          'weather_audio_file', 'weather_response_audio_path', 'weather_seconds', 'goodbye_seconds', 'goodbye_audio_file', 'goodbye_response_audio_path', 'transcript', 'reason', 'response_audio_path', 'tested_at']


AUDIO_SUFFIXES = {'.wav', '.mp3', '.m4a', '.flac', '.aiff', '.aac'}
PASS_CRITERION = ('Wakeup: có âm thanh phản hồi sau playback là PASS, không có là FAIL. '
                  'Tiếng ồn: có âm thanh phản hồi sau playback là FAIL, không có là PASS. Không kiểm tra câu chữ.')


def audio_files(folder):
    files = sorted(str(p.resolve()) for p in Path(folder).iterdir()
                   if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES)
    if not files:
        raise ValueError(f'Folder không chứa audio được hỗ trợ: {folder}')
    return files


def trial_plan(state):
    # Finish every wakeup repetition before starting any negative/noise trial.
    return [dict(audio_file=path, test_type=kind, repeat=iteration + 1)
            for kind, files in [('wakeup', state['files']), ('noise', state.get('noise_files', []))]
            for iteration in range(state['repeat']) for path in files]


def change_repeat(state, repeat):
    if repeat is None or repeat == state['repeat']:
        return
    if repeat <= 0:
        raise ValueError('Số vòng phải lớn hơn 0.')
    old_plan = trial_plan(state)
    candidate = dict(state, repeat=repeat)
    new_plan = trial_plan(candidate)
    completed = len(state['results'])
    if completed > len(new_plan) or old_plan[:completed] != new_plan[:completed]:
        raise ValueError('Không thể đổi số vòng này vì kế hoạch mới làm thay đổi các lượt đã lưu '
                         '(có thể đã sang bộ noise hoặc chạy vượt số vòng mới). Kết quả hiện tại được giữ nguyên.')
    state.setdefault('repeat_history', []).append(dict(previous_repeat=state['repeat'], new_repeat=repeat,
        changed_at=datetime.now().isoformat(), completed_tests=completed))
    state['repeat'] = repeat


def wav_seconds(path):
    with wave.open(str(path), 'rb') as audio:
        return audio.getnframes() / audio.getframerate()


def run_noise_cycle(client, settings, audio, response, goodbye_audio, timeout, goodbye_timeout, matcher=None):
    # Inspect the entire mic recording: the assistant may wake while noise is playing.
    if matcher is None:
        from .voice_matcher import VoiceMatcher
        from .wakeup_recognizer import WakeupRecognizer
        matcher = VoiceMatcher('data/audio/voice_test.mp3')
        matcher.recognizer = WakeupRecognizer()
    from .voice_matcher import decode
    identity = (str(audio.resolve()), audio.stat().st_mtime_ns)
    cache = getattr(matcher, '_noise_source_checks', {})
    if identity not in cache:
        source_pcm = decode(audio).astype('<i2').tobytes()
        source_check = matcher.check(source_pcm)
        if not source_check['detected']:
            source_check = matcher.recognizer.check(source_pcm)
        cache[identity] = source_check
        matcher._noise_source_checks = cache
    if cache[identity]['detected']:
        raise ValueError('Audio tiếng ồn đã chứa âm/lời xác nhận wakeup; không thể phân biệt nguồn âm. Chọn file âm tính khác.')
    capture(client, audio, response, timeout, stop_on_silence=False, calibrate=False)
    metadata = json.loads(response.with_suffix('.capture.json').read_text())
    with wave.open(str(response), 'rb') as wav:
        rate, channels = wav.getframerate(), wav.getnchannels()
        pcm = wav.readframes(wav.getnframes())
    match = matcher.check(pcm, rate, channels)
    if not match['detected']:
        match = matcher.recognizer.check(pcm, rate, channels)
    detected = match['detected']
    result = dict(status='FAIL' if detected else 'PASS', evaluation_version='noise_confirmation_v2',
                  assistant_response_detected=detected, voice_test_detected=detected,
                  assistant_response_seconds=match.get('onset_seconds'), voice_match_score=match.get('score'),
                  confirmation_detector=match.get('detector'), transcript=match.get('transcript', ''),
                  voice_reference=matcher.reference, noise_source_checked=True,
                  response_phase='noise_wakeup_confirmation' if detected else 'none',
                  monitored_seconds=len(pcm)/(2*rate*channels),
                  noise_observation_scope='during_and_after_playback_before_goodbye',
                  goodbye_audio_file=str(goodbye_audio), cleanup_status='PENDING', cleanup_pending=True,
                  reason=('Loa phát âm/lời xác nhận wakeup khi test tiếng ồn: kích hoạt nhầm.' if detected else
                          'Không nhận âm/lời xác nhận wakeup trong cửa sổ theo dõi.'),
                  latency_method='not_applicable_noise')
    atomic_json(response.with_suffix('.noise.json'), {**match, **result})
    result.update(play_goodbye(client, goodbye_audio, response.parent.parent/'prepared_audio'))
    atomic_json(response.with_suffix('.noise.json'), {**match, **result})
    return result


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
            playback_preroll_seconds=None, playback_warmup_seconds=1.5, calibrate=True, voice_matcher=None):
    """Start mic before playback; discard only frames before playback starts.

    The complete window is kept, including silence between chime and goodbye.
    """
    if (getattr(client, 'output_device_name', None) or '').startswith('Lumi Assistant Speaker - '):
        from .bluetooth_reconnect import ensure_connected
        if ensure_connected(client.output_device_name):
            # No recording/output streams have been opened yet in this capture.
            import sounddevice as sd
            sd._terminate()
            sd._initialize()
            client._resolved_input_device = None
        client._output_device_selected = False
    client._select_output_device()
    played_audio = prepare_playback(audio, destination.parent.parent / 'prepared_audio',
                                    getattr(client, 'playback_preroll_seconds', 0.)
                                    if playback_preroll_seconds is None else playback_preroll_seconds)
    if (getattr(client, 'output_device_name', '') or '').startswith('Jabra') :
        from .audio_transport import output_transport
        client._output_transport = output_transport(client.output_device_name)
    stream = open_microphone_with_recovery(client)
    process = None
    frames = []
    recognizer = getattr(voice_matcher, 'recognizer', None)
    executor = ThreadPoolExecutor(max_workers=1) if recognizer is not None else None
    recognition = None
    recognition_bytes = 0
    speech_seen = False
    quiet = 0.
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
        playback_limit = client.timeout_seconds
        if getattr(client, 'complete_pcm_playback', False):
            playback_limit = max(playback_limit, wav_seconds(played_audio) + playback_warmup_seconds + 30.)
        started = time.monotonic()
        finished = None
        finished_bytes = 0
        recorded_bytes = 0
        match = None
        last_match_time = -1.
        chunk_size = max(1, int(client.microphone_sample_rate * .05))
        while True:
            chunk, overflow = stream.read(chunk_size)
            if overflow:
                raise RuntimeError('Microphone overflow; không thể chấm bản thu bị mất dữ liệu.')
            frames.append(bytes(chunk))
            recorded_bytes += len(chunk)
            now = time.monotonic()
            if process.poll() is not None:
                if process.returncode:
                    raise RuntimeError(f'Playback lỗi: {process.returncode}')
                if finished is None:
                    finished = now
                    finished_bytes = recorded_bytes
                if recognizer is not None:
                    if _pcm16_rms(bytes(chunk)) >= max(150, threshold):
                        speech_seen = True
                        quiet = 0.
                    elif speech_seen:
                        quiet += len(chunk)/(2*client.microphone_channels*client.microphone_sample_rate)
                    if recognition is not None and recognition.done():
                        semantic = recognition.result()
                        recognition = None
                        if semantic['detected']:
                            match = semantic
                            print('  [VOICE] Nhận lời xác nhận: '+semantic['transcript'], flush=True)
                            break
                    if speech_seen and quiet >= .35 and recognition is None and recorded_bytes-recognition_bytes >= client.microphone_sample_rate:
                        recognition_bytes = recorded_bytes
                        recognition = executor.submit(recognizer.check, b''.join(frames),
                                                      client.microphone_sample_rate, client.microphone_channels,
                                                      finished_bytes/(2*client.microphone_sample_rate*client.microphone_channels))
                if voice_matcher is not None and (now - last_match_time >= .2):
                    last_match_time = now
                    pcm = b''.join(frames)[finished_bytes:]
                    match = voice_matcher.check(pcm, client.microphone_sample_rate, client.microphone_channels)
                    if match['detected']:
                        print('  [RESPONSE] Đã nhận âm thanh phản hồi, không kiểm tra câu chữ.', flush=True)
                        break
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
            elif now - started > playback_limit:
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
                if sys.exc_info()[0] is not None and executor is not None:
                    executor.shutdown(wait=False, cancel_futures=True)
    if executor is not None:
        try:
            if recognition is None and speech_seen and not (match or {}).get('detected'):
                recognition = executor.submit(recognizer.check, b''.join(frames),
                                              client.microphone_sample_rate, client.microphone_channels,
                                              finished_bytes/(2*client.microphone_sample_rate*client.microphone_channels))
            if recognition is not None:
                semantic = recognition.result()
                if semantic['detected']:
                    match = semantic
        finally:
            executor.shutdown(wait=True)
    with wave.open(str(destination), 'wb') as output:
        output.setnchannels(client.microphone_channels)
        output.setsampwidth(2)
        output.setframerate(client.microphone_sample_rate)
        output.writeframes(b''.join(frames))
    atomic_json(destination.with_suffix('.capture.json'), dict(
        playback_seconds=finished - started, response_detected=response_seen,
        output_device_name=getattr(client, 'output_device_name', None),
        input_device_name=getattr(client, 'microphone_device', None),
        output_transport=getattr(client, '_output_transport', 'unknown'),
        playback_end_recording_seconds=finished_bytes / (2*client.microphone_channels*client.microphone_sample_rate),
        voice_match=match,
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


def play_goodbye(client, audio, cache):
    """Cleanup is output-only: do not open a microphone or grade goodbye."""
    try:
        prepared = prepare_playback(audio, cache, .7)
        timeout = max(10., wav_seconds(prepared) + 10.)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        return dict(cleanup_status='ERROR', cleanup_pending=True, cleanup_error=f'{type(exc).__name__}: {exc}')
    failures = []
    for backend in ('pcm', 'afplay'):
        try:
            if (getattr(client, 'output_device_name', None) or '').startswith('Lumi Assistant Speaker - '):
                from .bluetooth_reconnect import ensure_connected
                ensure_connected(client.output_device_name)
            client._output_device_selected = False
            client._select_output_device()
            if backend == 'pcm':
                command = [sys.executable, '-m', 'speaker_e2e_ai_test.audio_player',
                           '--audio', str(prepared), '--device', client.output_device_name,
                           '--warmup-seconds', '.3']
            else:
                player = shutil.which('afplay')
                if not player:
                    raise RuntimeError('Không tìm thấy afplay dự phòng.')
                command = [player, str(prepared)]
            print(f'  [BYEBYE] {audio.name}, backend={backend}, timeout={timeout:.1f}s', flush=True)
            # run() kills and reaps a timed-out child before trying the fallback.
            subprocess.run(command, check=True, timeout=timeout)
            client._output_device_selected = False
            client._select_output_device()
            return dict(cleanup_status='DONE', cleanup_backend=backend, cleanup_pending=False, cleanup_error='')
        except (subprocess.SubprocessError, OSError, RuntimeError) as exc:
            failures.append(f'{backend}: {type(exc).__name__}: {exc}')
            print(f'  [BYEBYE] Lỗi {backend}; '+('thử đường phát dự phòng.' if backend == 'pcm' else 'dừng để tránh chồng lượt.'), flush=True)
    return dict(cleanup_status='ERROR', cleanup_pending=True, cleanup_error=' | '.join(failures))


def evaluate_sound_recording(response, matcher, kind):
    metadata = json.loads(response.with_suffix('.capture.json').read_text())
    software_boundary = metadata.get('playback_end_recording_seconds', metadata['playback_seconds'])
    guard_seconds = .08
    try:
        alignment = acoustic_playback_end(Path(metadata['source_audio']), response)
    except AlignmentError as exc:
        output = metadata.get('output_device_name') or ''
        if not (metadata.get('playback_backend') == 'complete_pcm'
                and metadata.get('output_transport') == 'coreaudio_device_type_usb'
                and output.startswith('Jabra') and output == metadata.get('input_device_name')):
            raise
        alignment = dict(acoustic_end_seconds=None, alignment_score=None,
                         alignment_method='jabra_usb_pcm_drain_fallback_v1',
                         alignment_warning=str(exc), output_transport=metadata['output_transport'])
        guard_seconds = .15
    boundary = max(software_boundary, alignment['acoustic_end_seconds'] or software_boundary)
    grading_boundary = boundary + guard_seconds
    reply = response.with_name(response.stem+'_sound_reply.wav')
    crop_reply(response, reply, grading_boundary)
    with wave.open(str(reply), 'rb') as audio:
        rate, channels = audio.getframerate(), audio.getnchannels()
        pcm = audio.readframes(audio.getnframes())
    if len(pcm)/(2*rate*channels) < matcher.min_active_seconds:
        raise AlignmentError('Bản thu kết thúc quá sớm sau audio nguồn; không đủ cửa sổ để chấm phản hồi.')
    match = matcher.check(pcm, rate, channels, require_silence=False)
    detected = match['detected']
    onset = match['onset_seconds']+guard_seconds if match['detected'] else None
    status = ('PASS' if detected else 'FAIL') if kind == 'wakeup' else ('FAIL' if detected else 'PASS')
    result = dict(status=status, evaluation_version='sound_response_v8',
        assistant_response_detected=detected, assistant_response_seconds=onset,
        **alignment, grading_start_seconds=grading_boundary, playback_guard_seconds=guard_seconds,
        confirmation_detector=match['detector'], voice_test_detected=None, voice_match_score=None,
        voice_reference='', transcript='', monitored_seconds=len(pcm)/(2*rate*channels),
        response_phase='after_playback' if detected else 'none',
        response_threshold=match['threshold'], response_min_active_seconds=match['min_active_seconds'],
        wakeup_response_latency_ms=round(onset*1000, 1) if detected and kind == 'wakeup' else None,
        wakeup_start_to_voice_ms=None,
        latency_method='sound_onset_after_playback_estimate' if kind == 'wakeup' else 'not_applicable_noise',
        reason=('Có âm thanh phản hồi sau playback; không kiểm tra nội dung.' if detected else
                'Không phát hiện âm thanh phản hồi đủ ngưỡng/thời lượng sau playback.'))
    if alignment['alignment_method'] == 'jabra_usb_pcm_drain_fallback_v1' and kind == 'wakeup':
        result['latency_method'] = 'usb_pcm_drain_sound_onset_estimate'
    if kind == 'noise':
        result.update(noise_observation_scope='after_playback_before_goodbye', noise_source_checked=False)
    else:
        prepared = prepare_playback(Path(metadata['source_audio']), response.parent.parent/'prepared_audio', .001)
        duration = max(0., wav_seconds(prepared)-.001)
        result['wakeup_start_to_voice_ms'] = round((duration+onset)*1000, 1) if detected else None
    atomic_json(reply.with_suffix('.json'), {**match, **result})
    return result


def run_sound_cycle(client, matcher, audio, response, goodbye_audio, timeout, kind):
    try:
        # Always keep the full window; a Bluetooth playback tail is not a reply.
        capture(client, audio, response, timeout, voice_matcher=None,
                calibrate=False, stop_on_silence=False)
        result = evaluate_sound_recording(response, matcher, kind)
    except Exception as exc:
        result = dict(status='ERROR', infrastructure_error=True,
                      error_kind='alignment' if isinstance(exc, AlignmentError) else 'audio',
                      reason=f'{type(exc).__name__}: {exc}', evaluation_version='sound_response_v8')
    result.update(goodbye_audio_file=str(goodbye_audio), cleanup_status='PENDING', cleanup_pending=True)
    sidecar = response.with_suffix('.response.json')
    atomic_json(sidecar, result)
    result.update(play_goodbye(client, goodbye_audio, response.parent.parent/'prepared_audio'))
    atomic_json(sidecar, result)
    return result


def run_voice_cycle(client, matcher, audio, response, weather_audio, goodbye_audio,
                    voice_timeout, weather_timeout, goodbye_timeout):
    cache = response.parent.parent/'prepared_audio'
    prepared = prepare_playback(audio, cache, .001)
    source_seconds = max(0., wav_seconds(prepared)-.001)
    capture(client, audio, response, voice_timeout, voice_matcher=matcher, calibrate=False)
    metadata = json.loads(response.with_suffix('.capture.json').read_text())
    match = metadata.get('voice_match') or dict(detected=False, score=0, onset_seconds=None,
                                              reference=matcher.reference)
    detected = match['detected']
    latency = match['onset_seconds'] if detected else None
    # Original source duration, without startup/warmup silence.
    result = dict(status='PASS' if detected else 'FAIL', evaluation_version='voice_confirmation_v3',
                  voice_test_detected=detected, voice_match_score=match['score'],
                  confirmation_detector=match.get('detector', 'spectral_template_v1'), transcript=match.get('transcript', ''),
                  voice_reference=matcher.reference, assistant_response_detected=detected,
                  assistant_response_seconds=latency,
                  wakeup_response_latency_ms=round(latency*1000, 1) if detected else None,
                  wakeup_start_to_voice_ms=round((source_seconds+latency)*1000, 1) if detected else None,
                  latency_method='voice_confirmation_onset_after_playback_estimate',
                  response_phase='wakeup_confirmation' if detected else 'none',
                  reason='Đã nhận âm mẫu hoặc lời xác nhận/hỏi hỗ trợ của loa.' if detected else 'Không nhận được âm mẫu hoặc lời xác nhận trong thời gian chờ.')
    if detected:
        print(f'  [LATENCY] Cuối wakeup → voice_test: {latency*1000:.1f} ms; '
              f'đầu wakeup → voice_test: {(source_seconds+latency)*1000:.1f} ms', flush=True)
    result.update(goodbye_audio_file=str(goodbye_audio), cleanup_pending=True, cleanup_status='PENDING')
    # Durable acknowledgement evidence must survive a cleanup playback failure.
    atomic_json(response.with_suffix('.voice.json'), {**match, **result})
    result.update(play_goodbye(client, goodbye_audio, cache))
    atomic_json(response.with_suffix('.voice.json'), {**match, **result})
    return result


def run_weather_cycle(client, evaluator, audio, response, weather_audio, goodbye_audio,
                      chime_timeout, weather_timeout, goodbye_timeout):
    weather_response = response.with_name(response.stem + '_weather.wav')
    goodbye_response = response.with_name(response.stem + '_goodbye.wav')
    if getattr(client, 'complete_pcm_playback', False):
        # One PCM sequence and one output stream: no process/microphone restart between commands.
        cache = response.parent.parent / 'prepared_audio'
        wake_pcm = prepare_playback(audio, cache, max(.7, getattr(client, 'playback_preroll_seconds', .7)))
        weather_pcm = prepare_playback(weather_audio, cache, .05)
        sequence = cache / (response.stem + '_wake_weather.wav')
        merge_recordings([wake_pcm, weather_pcm], sequence)
        weather_segment_seconds = wav_seconds(weather_pcm)
        print(f'  [SEQUENCE] {audio.name} → {weather_audio.name}; đệm chuyển 0,05 giây, không mở lại loa/mic.', flush=True)
        weather_duration = capture(client, sequence, weather_response, weather_timeout,
            stop_on_silence=True, silence_stop_seconds=1.2, minimum_response_seconds=2.,
            playback_preroll_seconds=0., calibrate=False)
        # Preserve the usual paths for resume/review; the full sequence is archived once per path.
        shutil.copy2(weather_response, response)
        metadata = json.loads(weather_response.with_suffix('.capture.json').read_text())
        metadata.update(source_audio=str(audio), weather_audio=str(weather_audio),
                        playback_mode='continuous_wake_weather', command_gap_seconds=.05,
                        wakeup_end_seconds=weather_duration - weather_segment_seconds,
                        wakeup_to_question_end_seconds=weather_segment_seconds)
        atomic_json(weather_response.with_suffix('.capture.json'), metadata)
        atomic_json(response.with_suffix('.capture.json'), metadata)
        wake_duration = weather_duration
    else:
        wake_duration = capture(client, audio, response, 0., stop_on_silence=False)
        weather_duration = capture(client, weather_audio, weather_response, weather_timeout,
                                   stop_on_silence=True, silence_stop_seconds=1.2, minimum_response_seconds=2.,
                                   playback_preroll_seconds=.05, playback_warmup_seconds=.05, calibrate=False)
    # End the turn promptly after the answer, without waiting for the network evaluator.
    bye_duration = capture(client, goodbye_audio, goodbye_response, goodbye_timeout)
    result = evaluate_weather_recordings(evaluator, audio, response, wake_duration, weather_audio,
                                         weather_response, weather_duration, chime_timeout, weather_timeout,
                                         goodbye_response=goodbye_response, goodbye_duration=bye_duration)
    result.update(goodbye_audio_file=str(goodbye_audio), goodbye_response_audio_path=str(goodbye_response))
    return result


def evaluate_weather_recordings(evaluator, audio, response, wake_duration, weather_audio,
                                weather_response, weather_duration, chime_timeout, weather_timeout,
                                goodbye_response=None, goodbye_duration=None):
    # Judge only audio AFTER the question; input speech and the goodbye phase are excluded.
    weather_reply = response.with_name(response.stem + '_weather_reply.wav')
    crop_reply(weather_response, weather_reply, weather_duration)
    settings = evaluator if isinstance(evaluator, dict) else {}
    metadata_path = weather_response.with_suffix('.capture.json')
    metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
    threshold = settings.get('threshold', max(500, metadata.get('threshold', 500)))
    data = check_recording(weather_reply, threshold=threshold,
                           min_active_seconds=settings.get('min_active_seconds', .2))
    atomic_json(weather_reply.with_suffix('.json'), data)
    detected = data['detected']
    offset = metadata.get('wakeup_to_question_end_seconds')
    latency = ((offset + data['first_active_seconds']) * 1000
               if detected and offset is not None else None)
    print(f'  [LOCAL] {data["status"]}: chỉ bản thu sau câu hỏi, '
          f'âm thanh liên tục {data["longest_active_seconds"]:.2f}s, ngưỡng RMS {threshold}', flush=True)
    return dict(evaluation_version='local_question_only_v4', status=data['status'],
        wakeup_response_latency_ms=round(latency, 1) if latency is not None else None,
        latency_method='estimated_after_question_includes_question' if latency is not None else 'unavailable',
        assistant_response_detected=detected, assistant_response_seconds=data['first_active_seconds'],
        response_phase='weather' if detected else 'none', goodbye_status='NOT_EVALUATED',
        goodbye_audio_check=None, weather_status='NOT_EVALUATED', weather_audio_file=str(weather_audio),
        weather_response_audio_path=str(weather_response), transcript='', local_audio_check=data,
        reason=('Bản thu sau câu hỏi có âm thanh phản hồi, không kiểm tra nội dung.' if detected
                else 'Bản thu sau câu hỏi không có âm thanh đủ ngưỡng/thời lượng.'))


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


def export_noise_report(run_dir, state, all_rows):
    rows = [r for r in all_rows if r.get('test_type') == 'noise']
    planned = len(state.get('noise_files', []))*state['repeat']
    passed = sum(r['status'] == 'PASS' for r in rows)
    failed = sum(r['status'] == 'FAIL' for r in rows)
    errors = len(rows)-passed-failed
    evaluated = passed+failed
    stats = {}
    for path in state.get('noise_files', []):
        stats.setdefault(Path(path).name, dict(audio_file=Path(path).name, total_tests=0, passed=0, failed=0, errors=0))
    for row in rows:
        name = row.get('audio_file', 'Unknown')
        item = stats.setdefault(name, dict(audio_file=name, total_tests=0, passed=0, failed=0, errors=0))
        item['total_tests'] += 1
        item[{'PASS':'passed', 'FAIL':'failed'}.get(row['status'], 'errors')] += 1
    summary = dict(test_type='noise', planned_tests=planned, total_tests=len(rows), passed=passed,
                   failed=failed, errors=errors, evaluated_tests=evaluated,
                   pass_percent=100*passed/evaluated if evaluated else 0,
                   fail_percent=100*failed/evaluated if evaluated else 0,
                   distance_m=state['distance_m'], test_environment=state.get('test_environment', 'Chưa cung cấp'),
                   pass_criterion='Noise v4/v5: có âm thanh phản hồi sau playback là FAIL; không có là PASS. Không yêu cầu khớp câu chữ.',
                   pending_cleanup_tests=sum(bool(r.get('cleanup_pending')) for r in rows),
                   by_audio=sorted(stats.values(), key=lambda x: (-x['failed'], x['audio_file'])))
    atomic_json(run_dir/'noise_summary.json', summary)
    for filename, records, fields in [('noise_report.csv', rows, FIELDS),
                                     ('noise_audio_summary.csv', summary['by_audio'],
                                      ['audio_file', 'total_tests', 'passed', 'failed', 'errors'])]:
        with (run_dir/filename).open('w', encoding='utf-8-sig', newline='') as output:
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            writer.writerows({k:r.get(k, '') for k in fields} for r in records)
    def table(records, fields):
        return '<table><tr>'+''.join('<th>'+html.escape(k)+'</th>' for k in fields)+'</tr>'+''.join(
            '<tr>'+''.join('<td>'+html.escape(str(r.get(k, '')))+'</td>' for k in fields)+'</tr>' for r in records)+'</table>'
    rate = summary['pass_percent']
    (run_dir/'noise_report.html').write_text(f'''<!doctype html><html lang="vi"><meta charset="utf-8">
<title>Báo cáo riêng tiếng ồn</title><style>body{{font:16px system-ui;margin:30px}}table{{border-collapse:collapse}}
th,td{{border:1px solid #ccc;padding:8px}}.chart{{display:flex;width:600px;max-width:100%;height:35px}}</style>
<h1>Báo cáo test tiếng ồn</h1><p>{html.escape(summary['pass_criterion'])}</p>
<p>Môi trường: {html.escape(summary['test_environment'])} • Khoảng cách: {summary['distance_m']} m</p>
<p>Đã chạy: {len(rows)}/{planned} • PASS: {passed} • FAIL (kích hoạt nhầm): {failed} • ERROR: {errors}</p>
<p>Trên {evaluated} lượt đã chấm: PASS {rate:.2f}% • FAIL {summary['fail_percent']:.2f}%.
ERROR là lỗi kỹ thuật/dữ liệu, không tính thành loa FAIL.</p>
<div class="chart"><div style="background:#16834b;width:{rate}%"></div><div style="background:#c33232;width:{summary['fail_percent']}%"></div></div>
<p>Xanh: PASS • Đỏ: FAIL. Dòng v4/v5 kiểm tra âm thanh sau playback, trước byebye; v2 cũ nhận lời xác nhận cả trong playback.
Dòng v1 cũ giữ tiêu chí cũ (xem evaluation_version), không tự đổi kết quả.
Nhận dạng qua mic vẫn có thể nghe sai hoặc nhầm tiếng từ nguồn khác; cần nghe lại các ca nghi ngờ.</p>
<h2>Số lần FAIL theo file tiếng ồn</h2>{table(summary['by_audio'], ['audio_file','total_tests','passed','failed','errors'])}
<h2>Chi tiết</h2><div style="overflow:auto">{table(rows, FIELDS)}</div></html>''', encoding='utf-8')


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
    export_noise_report(run_dir, state, rows)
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
    summary = dict(total_tests=total, planned_tests=len(trial_plan(state)),
                   passed=passed, failed=failed, pass_percent=rate,
                   fail_percent=fail_rate, errors=errors, error_percent=error_rate,
                   evaluated_tests=passed + failed,
                   evaluated_pass_percent=passed / (passed + failed) * 100 if passed + failed else 0,
                   distance_m=state['distance_m'],
                   test_environment=environment,
                   pass_criterion=state.get('pass_criterion', 'Theo tiêu chí đã lưu của phiên'),
                   completed=total == len(trial_plan(state)) and errors == 0
                       and not any(r.get('cleanup_pending') for r in rows),
                   capture_completed=total == len(trial_plan(state))
                       and not any(row.get('error_kind') == 'audio' for row in rows),
                   total_attempts=sum(1 + len(row.get('attempt_history', [])) for row in rows),
                   infrastructure_errors=sum(bool(row.get('infrastructure_error')) for row in rows))
    by_audio = {Path(path).name: dict(audio_file=Path(path).name, total_tests=0,
                passed=0, failed=0, errors=0) for path in state['files'] + state.get('noise_files', [])}
    for row in rows:
        name = row.get('audio_file', 'Không rõ file')
        stats = by_audio.setdefault(name, dict(audio_file=name, total_tests=0, passed=0, failed=0, errors=0))
        stats['total_tests'] += 1
        key = {'PASS': 'passed', 'FAIL': 'failed'}.get(row['status'], 'errors')
        stats[key] += 1
    audio_summary = sorted(by_audio.values(), key=lambda item: (-item['failed'], item['audio_file']))
    summary['by_audio'] = audio_summary
    summary['pending_cleanup_tests'] = sum(bool(r.get('cleanup_pending')) for r in rows)
    groups = []
    for kind in ('wakeup', 'noise'):
        selected = [r for r in rows if r.get('test_type', 'wakeup') == kind]
        planned = sum(t['test_type'] == kind for t in trial_plan(state))
        if not planned:
            continue
        good = sum(r['status'] == 'PASS' for r in selected)
        bad = sum(r['status'] == 'FAIL' for r in selected)
        latencies = sorted(r['wakeup_response_latency_ms'] for r in selected
                           if isinstance(r.get('wakeup_response_latency_ms'), (int, float)))
        groups.append(dict(test_type=kind, planned_tests=planned, total_tests=len(selected),
                           passed=good, failed=bad, errors=len(selected)-good-bad,
                           pass_percent=100*good/(good+bad) if good+bad else None,
                           latency_samples=len(latencies),
                           mean_wakeup_response_latency_ms=sum(latencies)/len(latencies) if latencies else None,
                           monitored_seconds=sum(r.get('monitored_seconds', 0) for r in selected)))
    summary['by_test_type'] = groups
    summary['measurement_limitations'] = ('Phát hiện năng lượng âm thanh, không xác định nguồn âm. '
        'V4 chỉ chấm âm thanh sau playback, có thể bỏ sót phản hồi trong lúc file đang phát và nhầm tiếng động bên ngoài. '
        'Xem latency_method từng lượt: voice_template đo đầu âm xác nhận trước câu hỏi; phiên cũ đo sau câu hỏi. '
        'Mốc kết thúc phát dựa trên tiến trình thu/phát, có sai số buffering/Bluetooth; không phải độ trễ model. ')
    group_table = ''.join('<tr>' + ''.join(f'<td>{html.escape(str(g[k]))}</td>' for k in
        ('test_type', 'total_tests', 'planned_tests', 'passed', 'failed', 'errors', 'pass_percent',
         'latency_samples', 'mean_wakeup_response_latency_ms')) + '</tr>' for g in groups)
    for g in groups:
        pct = g['pass_percent'] or 0
        group_table += (f'<tr><td colspan="9">{g["test_type"]}: '
                        f'<div class="chart"><div class="pass" style="width:{pct}%"></div>'
                        f'<div class="fail" style="width:{100-pct if g["passed"]+g["failed"] else 0}%"></div></div></td></tr>')
    with (run_dir / 'audio_summary.csv').open('w', encoding='utf-8-sig', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=['audio_file', 'total_tests', 'passed', 'failed', 'errors'])
        writer.writeheader()
        writer.writerows(audio_summary)
    audio_table = ''.join('<tr>' + ''.join(f'<td>{html.escape(str(item[key]))}</td>'
        for key in ('audio_file', 'total_tests', 'passed', 'failed', 'errors')) + '</tr>' for item in audio_summary)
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
<p>Xanh: PASS • Đỏ: FAIL • Cam: ERROR</p>
<h2>Kết quả theo loại bài test</h2>
<p>{html.escape(summary['measurement_limitations'])}</p>
<div style="overflow:auto"><table><tr><th>Loại</th><th>Đã chạy</th><th>Kế hoạch</th><th>PASS</th><th>FAIL</th><th>ERROR</th><th>PASS % (đã chấm)</th><th>Số mẫu độ trễ</th><th>Độ trễ TB (ms, xem latency_method)</th></tr>{group_table}</table></div>
<h2>Số lần FAIL theo file wakeup</h2>
<p>Thống kê theo kết quả hiện tại của từng lượt; ERROR không tính là FAIL. Các lần thử lại đã được thay thế không bị đếm trùng.</p>
<div style="overflow:auto"><table><tr><th>File wakeup</th><th>Tổng lượt</th><th>PASS</th><th>Số lần FAIL</th><th>ERROR</th></tr>{audio_table}</table></div>
<h2>Chi tiết từng lượt</h2><div style="overflow:auto"><table><tr>{headers}</tr>{table}</table></div></html>''', encoding='utf-8')


def needs_retry(row):
    return (row.get('status') == 'ERROR' or row.get('infrastructure_error')
            or row.get('reason', '').startswith(('RuntimeError: Gemini API HTTP',
                'TimeoutError:', 'PortAudioError:', "AttributeError: 'list' object")))


def run(args):
    if getattr(args, 'rejudge', False) and not args.resume:
        raise ValueError('--rejudge cần --resume để chấm bản thu đã lưu.')
    if getattr(args, 'retry_errors', False) and (not args.resume or getattr(args, 'rejudge', False)):
        raise ValueError('--retry-errors cần --resume và không dùng cùng --rejudge.')
    load_local_credentials()
    if args.resume:
        run_dir = Path(args.resume).resolve()
        state = json.loads((run_dir / 'state.json').read_text(encoding='utf-8'))
        if any(value is not None for value in (args.folder, args.distance, getattr(args, 'noise_folder', None))):
            raise ValueError('--resume giữ folder và khoảng cách đã lưu; chỉ có thể đổi số vòng bằng --repeat.')
    else:
        if args.folder is None or args.distance is None:
            raise ValueError('Lượt mới cần --folder và --distance (mét).')
        files = audio_files(args.folder)
        noise_files = audio_files(args.noise_folder) if getattr(args, 'noise_folder', None) else []
        voice_reference = Path(args.voice_reference).resolve() if getattr(args, 'voice_reference', None) else None
        state = dict(voice_reference=str(voice_reference) if voice_reference else None, voice_match_threshold=getattr(args, 'voice_match_threshold', .65), files=files, noise_files=noise_files, noise_timeout=getattr(args, 'noise_timeout', 8.), repeat=args.repeat or 1, distance_m=args.distance,
                     config=load_config(args.config), chime_timeout=args.chime_timeout,
                     goodbye_timeout=args.goodbye_timeout, results=[])
        goodbye_audio = Path(getattr(args, 'goodbye_audio', 'data/audio/byebye/byebye.mp3')).resolve()
        if not goodbye_audio.is_file():
            raise ValueError(f'Không tìm thấy audio kết thúc lượt: {goodbye_audio}')
        weather_audio = Path(getattr(args, 'weather_audio', 'data/audio/weather.mp3')).resolve()
        if voice_reference is None and not weather_audio.is_file():
            raise ValueError(f'Không tìm thấy audio hỏi thời tiết: {weather_audio}')
        state.update(pass_criterion='Chỉ kiểm tra âm thanh trong bản thu sau câu hỏi; byebye không tham gia kết quả', mode='wakeup_weather', weather_audio=str(weather_audio),
                     weather_timeout=getattr(args, 'weather_timeout', 20.),
                     playback_preroll_seconds=0.7, goodbye_audio=str(goodbye_audio),
                     timing='wakeup_chime_weather_answer_goodbye_then_ai', chime_timing_tolerance_seconds=0.25)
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
            change_repeat(state, getattr(args, 'repeat', None))
        state['inter_test_delay_min_seconds'] = 1.
        state['inter_test_delay_max_seconds'] = 2.
        if state.get('next_test_not_before', 0) > time.time()+2.:
            state['next_test_not_before'] = time.time()+random.uniform(1., 2.)
        if state.get('voice_reference'):
            state['timing'] = 'wakeup_confirmation_goodbye'
            state['weather_enabled'] = False
        if state.get('mode') == 'wakeup_weather':
            state['pass_criterion'] = PASS_CRITERION if state.get('voice_reference') else 'Có âm thanh sau câu hỏi là PASS; noise chỉ chấm sau playback.'
        set_test_environment(state, getattr(args, 'environment', None))
        atomic_json(run_dir / 'state.json', state)
        export_report(run_dir, state)
        retry_indices = [i for i, row in enumerate(state['results']) if needs_retry(row)]
        if len(state['results']) == len(trial_plan(state)) and not retry_indices and not any(r.get('cleanup_pending') for r in state['results']) and not getattr(args, 'rejudge', False):
            return run_dir
        client = build_e2e_speaker_client(state['config']['speaker'])
        if not isinstance(client, LocalPlaybackE2ESpeakerClient):
            raise ValueError('Wakeup test yêu cầu speaker.protocol=local_playback.')
        client.complete_pcm_playback = True
        client.playback_preroll_seconds = max(.7, state.get('playback_preroll_seconds', 0.))
        evaluator = (state['config'].get('local_audio_check', {}) if state.get('mode') == 'wakeup_weather'
                     else build_e2e_evaluator(state['config']['evaluator']))
        voice_matcher = None
        if state.get('voice_reference'):
            from .sound_response import SoundResponseMatcher
            settings = state['config'].get('local_audio_check', {})
            voice_matcher = SoundResponseMatcher(settings.get('threshold', 500), settings.get('min_active_seconds', .2))
        (run_dir / 'response_audio').mkdir(exist_ok=True)
        if getattr(args, 'rejudge', False) and voice_matcher is not None:
            for row in state['results']:
                if row.get('infrastructure_error') or row.get('evaluation_version') == 'sound_response_v8':
                    continue
                source = Path(row['response_audio_path'])
                if not source.exists() or not source.with_suffix('.capture.json').exists():
                    continue
                result = evaluate_sound_recording(source, voice_matcher, row.get('test_type', 'wakeup'))
                row.setdefault('evaluation_history', []).append({k:row.get(k) for k in
                    ('status','reason','evaluation_version','transcript','wakeup_response_latency_ms','confirmation_detector')})
                row.update(result)
                atomic_json(run_dir/'state.json', state)
                export_report(run_dir,state)
                print(f'[Review {row["sequence"]}] {row["status"]}: {row["reason"]}', flush=True)
            return run_dir
        if getattr(args, 'rejudge', False):
            state['pass_criterion'] = PASS_CRITERION if state.get('voice_reference') else 'Có âm thanh sau câu hỏi là PASS; noise chỉ chấm sau playback.'
            if state.get('mode') != 'wakeup_weather':
                raise ValueError('--rejudge chỉ áp dụng cho phiên hỏi thời tiết.')
            for row in state['results']:
                if row.get('test_type') == 'noise':
                    continue
                if row.get('evaluation_version') == 'local_question_only_v4' and not row.get('infrastructure_error'):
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
        for row in state['results']:
            if row.get('cleanup_pending'):
                print(f'[CLEANUP {row["sequence"]}] Chỉ phát lại byebye, giữ kết quả wakeup.', flush=True)
                row.update(play_goodbye(client, Path(state['goodbye_audio']), run_dir/'prepared_audio'))
                atomic_json(run_dir/'state.json', state)
                export_report(run_dir, state)
                if row.get('cleanup_pending'):
                    print('  Cleanup vẫn lỗi; giữ để thử lại, tiếp tục các lượt còn lại.', flush=True)
        plan = trial_plan(state)
        total = len(plan)
        retry_indices = [i for i in retry_indices if needs_retry(state['results'][i])]
        work_indices = retry_indices + ([] if getattr(args, 'retry_errors', False)
                                         else list(range(len(state['results']), total)))
        for position, index in enumerate(work_indices):
            remaining = state.get('next_test_not_before', 0.) - time.time()
            if remaining > 0:
                print(f'  [WAIT] Nghỉ {remaining:.1f} giây trước lượt tiếp theo...', flush=True)
                time.sleep(min(remaining, 2.))
            state.pop('next_test_not_before', None)
            trial = plan[index]
            audio = Path(trial['audio_file'])
            previous = state['results'][index] if index < len(state['results']) else None
            attempt = 1 + len(previous.get('attempt_history', [])) + 1 if previous else 1
            suffix = f'_attempt{attempt}' if attempt > 1 else ''
            response = run_dir / 'response_audio' / f'{index + 1:06d}{suffix}.wav'
            print(f'[{index + 1}/{total}] [{trial["test_type"]}] {audio.name} — {state["distance_m"]} m', flush=True)
            row = dict(output_device_name=state['config']['speaker'].get('output_device_name', ''), sequence=index + 1, audio_file=audio.name, attempt=attempt, repeat=trial['repeat'], test_type=trial['test_type'],
                       distance_m=state['distance_m'], test_environment=state['test_environment'],
                       status='FAIL', tested_at=datetime.now().isoformat(),
                       response_audio_path=str(response))
            try:
                if voice_matcher is not None:
                    row.update(run_sound_cycle(client, voice_matcher, audio, response, Path(state['goodbye_audio']),
                        state.get('noise_timeout', 8.) if trial['test_type'] == 'noise' else state['chime_timeout'], trial['test_type']))
                elif trial['test_type'] == 'noise':
                    row.update(run_noise_cycle(client, state['config'].get('local_audio_check', {}), audio, response,
                        Path(state['goodbye_audio']), state.get('noise_timeout', 8.), state['goodbye_timeout'], voice_matcher))
                elif voice_matcher is not None:
                    row.update(run_voice_cycle(client, voice_matcher, audio, response, Path(state['weather_audio']),
                        Path(state['goodbye_audio']), state['chime_timeout'], state['weather_timeout'], state['goodbye_timeout']))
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
            row['next_test_delay_seconds'] = 0.
            if position+1 < len(work_indices):
                delay = random.uniform(1., 2.)
                row['next_test_delay_seconds'] = round(delay, 3)
                state['next_test_not_before'] = time.time()+delay
            atomic_json(run_dir / 'state.json', state)
            export_report(run_dir, state)
            print(f'  {row["status"]}: {row["reason"]}', flush=True)
            if row.get('cleanup_pending'):
                print('  Byebye chưa hoàn tất; đã lưu để thử lại. Tiếp tục lượt kế tiếp.', flush=True)
            if row['status'] == 'ERROR':
                print('  Đã lưu lượt ERROR để chạy lại; tiếp tục các lượt còn lại.', flush=True)
        unresolved = sum(bool(needs_retry(row)) for row in state['results'])
        print(f'Đã xử lý {len(state["results"])}/{total} lượt; còn {unresolved} lượt ERROR có thể chạy lại bằng --resume --retry-errors.', flush=True)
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
    parser.add_argument('--voice-reference', default='data/audio/voice_test.mp3', help='Tham số tương thích lệnh cũ; không đối chiếu mẫu trong chế độ chấm âm thanh v4')
    parser.add_argument('--voice-match-threshold', type=positive, default=.65, help='Ngưỡng khớp mẫu (0, 1]')
    parser.add_argument('--folder', help='Folder audio có wakeup word')
    parser.add_argument('--noise-folder', help='Folder chỉ có tiếng ồn; chạy sau toàn bộ bài wakeup')
    parser.add_argument('--noise-timeout', type=positive, default=8., help='Số giây nghe sau mỗi file tiếng ồn')
    parser.add_argument('--repeat', type=positive_int)
    parser.add_argument('--distance', type=positive, help='Khoảng cách test, đơn vị mét')
    parser.add_argument('--environment', help='Mô tả môi trường test, ví dụ: phòng kín, yên tĩnh, bật điều hòa')
    parser.add_argument('--retry-errors', action='store_true', help='Chỉ phát lại các lượt ERROR trong phiên --resume; giữ lịch sử và bỏ qua PASS/FAIL')
    parser.add_argument('--resume', help='Thư mục kết quả cần chạy tiếp')
    parser.add_argument('--output', default='data/runs')
    parser.add_argument('--chime-timeout', type=positive, default=8.)
    parser.add_argument('--goodbye-timeout', type=positive, default=5., help='Thời hạn phản hồi sau audio tạm biệt')
    parser.add_argument('--goodbye-audio', default='data/audio/byebye/byebye.mp3')
    parser.add_argument('--weather-audio', default='data/audio/weather.mp3')
    parser.add_argument('--weather-timeout', type=positive, default=20.)
    parser.add_argument('--rejudge', action='store_true', help='Chấm lại bản thu đã lưu khi resume, không phát lại audio')
    args = parser.parse_args()
    try:
        from .keep_awake import keep_awake
        with keep_awake():
            run(args)
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f'Lỗi: {exc}\n')


if __name__ == '__main__':
    main()
