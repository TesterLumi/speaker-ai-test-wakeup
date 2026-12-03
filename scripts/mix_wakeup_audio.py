"""Preserve complete wakeup recordings and add three synthetic-noise variants."""
import argparse
import hashlib
import json
from pathlib import Path

from mix_negative_audio import BACKGROUNDS, SUFFIXES, info, run


def build(folder, noise_folder):
    sources = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUFFIXES
                     and not p.name.startswith('wake_mixed_'))
    if not sources:
        raise ValueError('Không tìm thấy audio wakeup gốc.')
    if len({p.stem for p in sources}) != len(sources):
        raise ValueError('Các file gốc trùng stem; hãy đổi tên trước để không ghi đè mix.')
    originals = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
    for _, name in BACKGROUNDS:
        if not (noise_folder/name).is_file():
            raise ValueError(f'Thiếu tiếng ồn nền: {noise_folder/name}')
    graph = ('[0:a]aresample=48000,aformat=channel_layouts=mono,'
             'loudnorm=I=-20:TP=-6:LRA=7,aresample=48000,adelay=700:all=1,apad=pad_dur=1[s];'
             '[1:a]aresample=48000,aformat=channel_layouts=mono,'
             'loudnorm=I=-30:TP=-6:LRA=7,aresample=48000[n];'
             '[s][n]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.5:level=false[out]')
    generated = {}
    for source in sources:
        for kind, background in BACKGROUNDS:
            destination = folder/f'wake_mixed_{source.stem}_{kind}.wav'
            run(['ffmpeg', '-v', 'error', '-y', '-i', str(source), '-stream_loop', '-1',
                 '-i', str(noise_folder/background), '-filter_complex', graph, '-map', '[out]',
                 '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(destination)])
            generated[destination.name] = dict(category='wakeup_with_synthetic_noise', synthetic='background_only',
                speech_source=source.name, speech_source_sha256=originals[source],
                noise_source=str(noise_folder/background),
                noise_source_sha256=hashlib.sha256((noise_folder/background).read_bytes()).hexdigest(),
                speech_target_lufs=-20, noise_target_lufs=-30, nominal_snr_db=10,
                speech_preroll_seconds=.7, speech_tail_seconds=1.)
            print(destination.name, flush=True)
    entries = []
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() not in SUFFIXES:
            continue
        entry = dict(file=path.name, expected_wakeup=True, label_status='user_supplied_positive_candidate',
                     **generated.get(path.name, dict(category='original_wakeup', synthetic=False)), **info(path))
        if path.name in generated:
            assert entry['clipped_samples'] == 0 and entry['peak_dbfs'] <= -5.9
        entries.append(entry)
    indexed = {e['file']:e for e in entries}
    for name, provenance in generated.items():
        assert abs(indexed[name]['duration_seconds'] - indexed[provenance['speech_source']]['duration_seconds'] - 1.7) < .06
    for path, digest in originals.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, 'File gốc đã thay đổi!'
    manifest = dict(version=1, wakeword_target='OK Lumi', files=entries, total_files=len(entries),
                    original_files=len(sources), generated_mix_files=len(generated),
                    total_duration_seconds=round(sum(e['duration_seconds'] for e in entries), 3),
                    limitations=['Original recordings are retained in full; no manual transcription verification.',
                                 '10 dB is the nominal LUFS target difference, not measured acoustic SNR.',
                                 'Generated audio is not a device-microphone validation recording.'])
    target = folder/'wakeup_audio_manifest.json'
    if target.exists():
        backups = folder.parent/'originals'/'wakeup_manifests'
        backups.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()[:12]
        (backups/f'wakeup_audio_manifest-{digest}.json').write_bytes(target.read_bytes())
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    temporary.replace(target)
    print(json.dumps({k:v for k,v in manifest.items() if k not in ('files','limitations')}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder', type=Path, default=Path('data/audio/wakeup'))
    parser.add_argument('--noise-folder', type=Path, default=Path('data/audio/noise'))
    args = parser.parse_args()
    build(args.folder, args.noise_folder)
