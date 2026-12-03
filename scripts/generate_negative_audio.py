"""Create synthetic noise and near-wakeword candidates using macOS say/ffmpeg."""
from __future__ import annotations

import argparse
from array import array
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import wave


PHRASES = [
    ('o_ke_luu_y', 'Ô kê, lưu ý giúp mình.', 'Linh', 165),
    ('o_ke_mua_mi', 'Ô kê, mua mì giúp mình.', 'Linh', 175),
    ('o_ke_lui_di', 'Ô kê, lùi đi một chút.', 'Linh', 165),
    ('o_ke_ru_di', 'Ô kê, rủ đi ăn nhé.', 'Linh', 185),
    ('o_kia_co_my', 'Ô kìa, cô My đến rồi.', 'Linh', 165),
    ('o_ke_luu_lai', 'Ô kê, lưu lại giúp mình.', 'Linh', 190),
    ('co_my_lay_mi', 'Cô My lấy mì cho bé.', 'Linh', 180),
    ('luu_y_hom_nay', 'Lưu ý, hôm nay trời có mưa.', 'Linh', 160),
    ('o_ke_lau_di', 'Ô kê, lau đi giúp mình.', 'Linh', 175),
    ('o_kia_lu_meo', 'Ô kìa, lũ mèo đang chơi.', 'Linh', 185),
    ('okay_lucy', 'Okay, Lucy. Please come here.', 'Daniel', 175),
    ('okay_ruby', 'Okay, Ruby. See you later.', 'Daniel', 165),
]

NOISE = [
    ('fan_hiss', 'Tiếng gió/quạt tổng hợp',
     'anoisesrc=color=pink:amplitude=0.22:duration=12:seed=101,lowpass=f=1600'),
    ('rain_hiss', 'Tiếng mưa tổng hợp',
     'anoisesrc=color=white:amplitude=0.16:duration=12:seed=102,highpass=f=550,lowpass=f=7500'),
    ('low_rumble', 'Tiếng ù trầm tổng hợp',
     'anoisesrc=color=brown:amplitude=0.4:duration=12:seed=103,highpass=f=45,lowpass=f=650'),
    ('radio_hiss', 'Nhiễu dải giọng nói tổng hợp, không có lời',
     'anoisesrc=color=white:amplitude=0.26:duration=12:seed=104,highpass=f=350,lowpass=f=3400'),
    ('pulsed_noise', 'Nhiễu ngắt nhịp gần tiết tấu lời nói, không có lời',
     'anoisesrc=color=pink:amplitude=0.3:duration=12:seed=105,highpass=f=180,lowpass=f=4300,tremolo=f=4:d=0.85'),
    ('mechanical_hum', 'Tiếng ù máy tổng hợp có dao động',
     'aevalsrc=0.07*sin(2*PI*100*t)+0.035*sin(2*PI*200*t)+0.015*sin(2*PI*780*t):s=48000:d=12,tremolo=f=2:d=0.35'),
]


def command(args):
    subprocess.run(args, check=True, capture_output=True, timeout=120)


def wav_info(path):
    with wave.open(str(path), 'rb') as audio:
        assert audio.getsampwidth() == 2 and audio.getnchannels() == 1
        samples = array('h', audio.readframes(audio.getnframes()))
        peak = max(abs(x) for x in samples)
        assert peak > 0, f'Silent file: {path}'
        assert peak < 32767, f'Clipped file: {path}'
        rms = math.sqrt(sum(x*x for x in samples) / len(samples))
        return dict(duration_seconds=round(len(samples)/audio.getframerate(), 3),
                    sample_rate=audio.getframerate(), channels=1, pcm_bits=16,
                    peak_dbfs=round(20*math.log10(peak/32768), 2),
                    rms_dbfs=round(20*math.log10(rms/32768), 2),
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def generate(output):
    for tool in ('say', 'ffmpeg'):
        if not shutil.which(tool):
            raise RuntimeError(f'Cần {tool}; script tạo giọng nói dùng macOS.')
    output.mkdir(parents=True, exist_ok=True)
    if any(output.glob('neg_*')):
        raise ValueError('Đã có neg_* trong thư mục đích; chọn --output khác để không ghi đè.')
    entries = []

    def register(path, category, **extra):
        entries.append(dict(file=path.name, category=category, expected_wakeup=False,
                            label_status='candidate_needs_human_review', synthetic=True,
                            **extra, **wav_info(path)))
        print(f'{path.name}: {entries[-1]["duration_seconds"]}s', flush=True)

    with tempfile.TemporaryDirectory(prefix='negative-audio-') as temporary:
        raw = Path(temporary)/'voice.aiff'
        for i, (name, text, voice, rate) in enumerate(PHRASES, 1):
            command(['say', '-v', voice, '-r', str(rate), '-o', str(raw), text])
            path = output/f'neg_speech_{i:02d}_{name}.wav'
            command(['ffmpeg', '-v', 'error', '-y', '-i', str(raw), '-af',
                     'highpass=f=80,loudnorm=I=-20:TP=-6:LRA=7,adelay=350:all=1,apad=pad_dur=1',
                     '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(path)])
            register(path, 'near_phonetic_speech', text=text, voice=voice, words_per_minute=rate)

        for i, (name, description, source) in enumerate(NOISE, 1):
            path = output/f'neg_noise_{i:02d}_{name}.wav'
            command(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', source,
                     '-af', 'afade=t=in:d=0.15,afade=t=out:st=11.7:d=0.3,alimiter=limit=0.5:level=false',
                     '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(path)])
            register(path, 'synthetic_noise', description=description)

        for i in range(6):
            speech = output/entries[i]['file']
            noise = output/entries[12+i]['file']
            path = output/f'neg_mixed_{i+1:02d}_{PHRASES[i][0]}_{NOISE[i][0]}.wav'
            command(['ffmpeg', '-v', 'error', '-y', '-i', str(speech), '-i', str(noise),
                     '-filter_complex',
                     '[0:a]adelay=1000:all=1[s];[1:a]volume=0.3[n];'
                     '[s][n]amix=inputs=2:duration=longest:normalize=0,'
                     'alimiter=limit=0.5:level=false[out]', '-map', '[out]',
                     '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(path)])
            register(path, 'near_phonetic_speech_with_noise', text=PHRASES[i][1],
                     voice=PHRASES[i][2], speech_source=speech.name, noise_source=noise.name,
                     noise_gain=0.3)

    manifest = dict(version=1, wakeword_target='OK Lumi', files=entries,
                    total_files=len(entries),
                    total_duration_seconds=round(sum(x['duration_seconds'] for x in entries), 3),
                    limitations=['Synthetic development candidates, not device-recorded validation data.',
                                 'No full target wakeword deliberately included in the text.',
                                 'Listen and agree alias/phonetic label rules with developers before acceptance testing.',
                                 'No measured false-trigger probability; similar wording alone does not prove confusion.'])
    (output/'negative_audio_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(f'Total: {len(entries)} files, {manifest["total_duration_seconds"]} seconds')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('data/audio/noise'))
    generate(parser.parse_args().output)
