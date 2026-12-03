"""Add synthetic surrounding conversation and mixtures; preserve existing audio."""
import hashlib
import json
import tempfile
from pathlib import Path

from mix_negative_audio import info, run, SUFFIXES

ROOT=Path('data/audio')
TEXTS=[
 ('Linh',165,'Chiều nay mình đi chợ mua rau và trái cây nhé. Bạn nhớ mang theo túi vải. Bữa tối hôm nay cả nhà ăn cơm với cá và canh. Cuốn sách trên bàn là của bạn phải không. Ngày mai chúng ta đi công viên lúc tám giờ. Mình đang tìm chiếc áo màu xanh trong tủ.'),
 ('Linh',195,'Bạn đã xem bộ phim hôm qua chưa. Cảnh quay ở bờ biển rất đẹp. Cuối tuần này chúng mình gặp nhau ở quán cà phê gần công viên. Trên đường về nhớ mua thêm sữa và bánh mì. Mấy chậu cây ngoài ban công cần được tưới nước. Chiếc ghế bên cửa sổ đang còn trống.'),
 ('Daniel',175,'We are planning a picnic in the park this weekend. Please bring some sandwiches and fruit. The train leaves at nine in the morning. I left the blue notebook on the kitchen table. We can visit the museum after lunch and walk along the river before dinner.'),
 ('Samantha',185,'The garden looks lovely this afternoon. We planted tomatoes and flowers last week. Have you seen the new book on the shelf. Our friends are coming over for dinner on Saturday. There are fresh apples and oranges in the basket. Let us take a walk by the lake tomorrow.')]


def build():
    backgrounds=ROOT/'backgrounds';backgrounds.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='conversation-') as temp:
        tracks=[]
        for i,(voice,rate,text) in enumerate(TEXTS):
            path=Path(temp)/f'voice{i}.aiff'
            run(['say','-v',voice,'-r',str(rate),'-o',str(path),text]);tracks.append(path)
        variants=[('conversation_vi',[(0,0),(1,1100)]),
                  ('conversation_crowd',[(0,0),(1,700),(2,1400),(3,2100)])]
        for name,parts in variants:
            target=backgrounds/f'{name}.wav'
            if target.exists():raise ValueError(f'Đã tồn tại {target}; không ghi đè.')
            args=['ffmpeg','-v','error','-y']
            filters=[]
            for i,(track,delay) in enumerate(parts):
                args+=['-i',str(tracks[track])]
                filters.append(f'[{i}:a]aresample=48000,aformat=channel_layouts=mono,adelay={delay}:all=1[v{i}]')
            inputs=''.join(f'[v{i}]' for i in range(len(parts)))
            filters.append(inputs+f'amix=inputs={len(parts)}:duration=longest:normalize=1,'
                'atrim=duration=25,loudnorm=I=-24:TP=-6:LRA=7,aresample=48000,'
                'afade=t=in:d=0.2,afade=t=out:st=24.5:d=0.5,alimiter=limit=0.5:level=false[out]')
            run(args+['-filter_complex',';'.join(filters),'-map','[out]','-ar','48000','-ac','1','-c:a','pcm_s16le',str(target)])
    created={}
    for kind in ['wakeup','noise']:
        folder=ROOT/kind
        sources=sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUFFIXES
                       and not p.name.startswith(('wake_mixed_','neg_mixed_','neg_noise_','neg_conversation_')))
        originals={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
        additions={}
        for source in sources:
            for name in ['conversation_vi','conversation_crowd']:
                background=backgrounds/f'{name}.wav'
                target=folder/f'{"wake" if kind=="wakeup" else "neg"}_mixed_conversation_{source.stem}_{name}.wav'
                if target.exists():raise ValueError(f'Đã tồn tại {target}')
                graph=('[0:a]aresample=48000,aformat=channel_layouts=mono,loudnorm=I=-20:TP=-6:LRA=7,'
                       'aresample=48000,adelay=700:all=1,apad=pad_dur=1[s];'
                       '[1:a]loudnorm=I=-30:TP=-6:LRA=7,aresample=48000,aformat=channel_layouts=mono[n];'
                       '[s][n]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.5:level=false[out]')
                run(['ffmpeg','-v','error','-y','-i',str(source),'-stream_loop','-1','-i',str(background),
                     '-filter_complex',graph,'-map','[out]','-ar','48000','-ac','1','-c:a','pcm_s16le',str(target)])
                additions[target.name]=dict(category=f'{kind}_with_synthetic_conversation',synthetic='background_only',
                    speech_source=source.name,speech_source_sha256=originals[source],noise_source=str(background),
                    speech_target_lufs=-20,noise_target_lufs=-30,nominal_snr_db=10,
                    speech_preroll_seconds=.7,speech_tail_seconds=1,
                    expected_wakeup=None if kind=='noise' and source.name=='ok_lu_mi.m4a' else kind=='wakeup',
                    label_status='needs_review_possible_wakeword' if source.name=='ok_lu_mi.m4a' and kind=='noise' else 'candidate_needs_human_review')
                print(target.name,flush=True)
        if kind=='noise':
            for name in ['conversation_vi','conversation_crowd']:
                target=folder/f'neg_conversation_{name}.wav'
                if target.exists():raise ValueError(f'Đã tồn tại {target}')
                target.write_bytes((backgrounds/f'{name}.wav').read_bytes())
                additions[target.name]=dict(category='synthetic_conversation_only',synthetic=True,expected_wakeup=False,
                    label_status='candidate_needs_human_review',noise_source=str(backgrounds/f'{name}.wav'))
        manifest=folder/('wakeup_audio_manifest.json' if kind=='wakeup' else 'negative_audio_manifest.json')
        old=json.loads(manifest.read_text());indexed={e['file']:e for e in old['files']}
        entries=[]
        for path in sorted(folder.iterdir()):
            if path.is_file() and path.suffix.lower() in SUFFIXES:
                entry=dict(indexed.get(path.name,{}));entry.update(additions.get(path.name,{}));entry.update(file=path.name,**info(path))
                if path.name in additions:
                    assert entry['clipped_samples']==0
                    if 'speech_source' in entry:
                        src=info(folder/entry['speech_source'])
                        assert abs(entry['duration_seconds']-src['duration_seconds']-1.7)<.06
                entries.append(entry)
        for path,digest in originals.items():assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
        backup=ROOT/'originals'/'conversation_manifests';backup.mkdir(parents=True,exist_ok=True)
        (backup/(kind+'-'+hashlib.sha256(manifest.read_bytes()).hexdigest()[:12]+'.json')).write_bytes(manifest.read_bytes())
        old.update(files=entries,total_files=len(entries),total_duration_seconds=round(sum(e['duration_seconds'] for e in entries),3),
                   generated_mix_files=sum('speech_source' in e for e in entries),
                   conversation_added_files=len(additions),conversation_background='Synthetic overlapping TTS; not real environment recordings.')
        manifest.write_text(json.dumps(old,ensure_ascii=False,indent=2)+'\n')
        created[kind]=len(additions)
    (backgrounds/'conversation_sources.json').write_text(json.dumps(dict(voices=[dict(voice=v,rate=r,text=t) for v,r,t in TEXTS],
        backgrounds=[dict(file=p.name,**info(p)) for p in sorted(backgrounds.glob('conversation_*.wav'))],
        note='Synthetic overlapping voices; no target wakeword or assistant acknowledgement intentionally scripted.'),ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(created))


if __name__=='__main__':build()
