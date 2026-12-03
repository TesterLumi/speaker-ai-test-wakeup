"""Mix user M4A recordings with noise and rebuild the manifest from actual files."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np

SUFFIXES = {'.wav', '.mp3', '.m4a', '.flac', '.aiff', '.aac'}
BACKGROUNDS = [('fan_hiss', 'neg_noise_01_fan_hiss.wav'),
               ('rain_hiss', 'neg_noise_02_rain_hiss.wav'),
               ('radio_hiss', 'neg_noise_04_radio_hiss.wav')]


def run(args):
    return subprocess.run(args, check=True, capture_output=True, timeout=120).stdout


def info(path):
    probe = json.loads(run(['ffprobe', '-v', 'error', '-select_streams', 'a:0',
                           '-show_entries', 'stream=codec_name,sample_rate,channels,bits_per_sample:format=duration',
                           '-of', 'json', str(path)]))
    stream = probe['streams'][0]
    pcm = run(['ffmpeg', '-v', 'error', '-i', str(path), '-ar', '48000', '-ac', '1', '-f', 's16le', '-'])
    samples = np.frombuffer(pcm, dtype='<i2').astype(np.float64)
    peak = np.max(abs(samples), initial=0)
    rms = float(np.sqrt(np.mean(samples**2))) if len(samples) else 0
    return dict(duration_seconds=round(len(samples)/48000, 3), sample_rate=int(stream['sample_rate']),
                channels=int(stream['channels']), codec=stream['codec_name'],
                pcm_bits=stream.get('bits_per_sample') or None,
                peak_dbfs=round(float(20*np.log10(peak/32768)), 2) if peak else None,
                rms_dbfs=round(float(20*np.log10(rms/32768)), 2) if rms else None,
                clipped_samples=int(np.count_nonzero(abs(samples) >= 32767)),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def build(folder):
    manifest_path = folder/'negative_audio_manifest.json'
    previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    old = {e['file']:e for e in previous.get('files', [])}
    sources = sorted(folder.glob('*.m4a'))
    if not sources:
        raise ValueError('Không có file .m4a người dùng trong thư mục.')
    for _, name in BACKGROUNDS:
        if not (folder/name).is_file():
            raise ValueError(f'Thiếu noise nền: {name}')
    generated = {}
    for source in sources:
        for name, background in BACKGROUNDS:
            destination = folder/f'neg_mixed_uploaded_{source.stem}_{name}.wav'
            # Keep the speech once, complete. Loop background if speech exceeds its duration.
            # Normalize independently before mixing to maintain a nominal 10 dB SNR.
            graph = ('[0:a]aresample=48000,aformat=channel_layouts=mono,'
                     'loudnorm=I=-20:TP=-6:LRA=7,aresample=48000,adelay=700:all=1,apad=pad_dur=1[s];'
                     '[1:a]aresample=48000,aformat=channel_layouts=mono,'
                     'loudnorm=I=-30:TP=-6:LRA=7,aresample=48000[n];'
                     '[s][n]amix=inputs=2:duration=first:normalize=0,'
                     'alimiter=limit=0.5:level=false[out]')
            run(['ffmpeg', '-v', 'error', '-y', '-i', str(source), '-stream_loop', '-1',
                 '-i', str(folder/background), '-filter_complex', graph, '-map', '[out]',
                 '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(destination)])
            generated[destination.name] = dict(speech_source=source.name, noise_source=background,
                category='user_speech_with_synthetic_noise', synthetic='background_only',
                speech_target_lufs=-20, noise_target_lufs=-30, nominal_snr_db=10,
                speech_preroll_seconds=.7, speech_tail_seconds=1,
                processing='Full source once; LUFS normalization then mix; peak limiter -6.02 dBFS. SNR is nominal, not measured.')
            print(destination.name, flush=True)
    entries = []
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() not in SUFFIXES:
            continue
        if path.name in generated:
            entry = dict(file=path.name, **generated[path.name])
            source_name = entry['speech_source']
        elif path in sources:
            entry = dict(file=path.name, category='user_uploaded_speech', synthetic=False,
                         provenance='User-provided recording; text not transcribed or verified.')
            source_name = path.name
        else:
            entry = dict(old.get(path.name, {}))
            entry.update(file=path.name)
            source_name = path.name
        ambiguous = source_name == 'ok_lu_mi.m4a'
        entry.update(expected_wakeup=None if ambiguous else False,
                     label_status='needs_review_possible_wakeword' if ambiguous else 'candidate_needs_human_review',
                     **info(path))
        if ambiguous:
            entry['label_note'] = 'Filename may represent the full phonetic wakeword OK Lumi. Listen and confirm its label before negative acceptance testing.'
        if path.name in generated:
            assert entry['clipped_samples'] == 0 and entry['peak_dbfs'] is not None
        entries.append(entry)
    manifest = dict(version=2, wakeword_target='OK Lumi', files=entries, total_files=len(entries),
                    source_upload_files=len(sources), generated_mix_files=len(generated),
                    total_duration_seconds=round(sum(e['duration_seconds'] for e in entries), 3),
                    removed_missing_files=[e['file'] for e in previous.get('files', []) if not (folder/e['file']).is_file()],
                    limitations=['Labels are provisional; audio content has not been manually verified.',
                                 'ok_lu_mi and its mixtures need review: may contain the actual wakeword.',
                                 'Nominal SNR uses LUFS target difference, not a measured acoustic SNR.',
                                 'Only files actually present in this folder are listed.'])
    # Keep the previous manifest outside the playable audio folder.
    if manifest_path.exists():
        backups = folder.parent/'originals'/'negative_manifests'
        backups.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()[:12]
        (backups/f'negative_audio_manifest-{digest}.json').write_bytes(manifest_path.read_bytes())
    temporary = manifest_path.with_suffix('.tmp')
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    temporary.replace(manifest_path)
    print(json.dumps({k:v for k,v in manifest.items() if k not in ('files', 'limitations', 'removed_missing_files')}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder', type=Path, default=Path('data/audio/noise'))
    build(parser.parse_args().folder)
