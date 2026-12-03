"""Locate the stimulus in microphone audio before grading any response."""
import wave
import numpy as np
from .voice_matcher import decode


class AlignmentError(RuntimeError):
    """Recording cannot be graded reliably; this is not an audio-device outage."""


def segment_consensus(reference, observed, window=8000, minimum_segments=2, tolerance=.12):
    candidates = []
    rate = 16000
    for start in range(0, len(reference)-window+1, window):
        template = reference[start:start+window].copy()
        template -= template.mean()
        norm = np.linalg.norm(template)
        if norm < 1e-6:
            continue
        n = len(template)
        size = 1 << (len(observed)+n-2).bit_length()
        c = np.fft.irfft(np.fft.rfft(observed,size)*np.fft.rfft(template[::-1],size),size)[n-1:len(observed)]
        sums = np.r_[0.,np.cumsum(observed)]
        energy = np.r_[0.,np.cumsum(observed**2)]
        variance = np.maximum(1.,energy[n:]-energy[:-n]-(sums[n:]-sums[:-n])**2/n)
        scores = abs(c)/(np.sqrt(variance)*norm)
        index = int(np.argmax(scores))
        if scores[index] >= .30:
            candidates.append((index/rate-start/rate,float(scores[index])))
    clusters = [[item for item in candidates if 0 <= item[0]-center[0] <= tolerance] for center in candidates]
    if not clusters:
        return None
    cluster = max(clusters,key=lambda group:(len(group),sum(item[1] for item in group)))
    if len(cluster) < minimum_segments:
        return None
    # Latest agreeing offset avoids grading the remaining delayed source tail.
    return dict(acoustic_end_seconds=round(max(t for t,_ in cluster)+len(reference)/rate,6),
                alignment_score=round(min(score for _,score in cluster),4),
                alignment_method='microphone_source_segment_consensus_v2',
                alignment_segments=len(cluster), alignment_window_seconds=window/rate, alignment_offset_spread_seconds=round(max(t for t,_ in cluster)-min(t for t,_ in cluster),4))


def voice_band(samples):
    """Smooth zero-phase band limit, used only to align source and microphone."""
    if len(samples) < 2:
        return samples.copy()
    frequency = np.fft.rfftfreq(len(samples),1/16000)
    gain = np.clip((frequency-150)/150,0,1)*np.clip((4500-frequency)/1000,0,1)
    return np.fft.irfft(np.fft.rfft(samples)*gain,len(samples))


def acoustic_playback_end(source, recording, minimum_score=.25):
    reference = decode(source).astype(np.float64)
    with wave.open(str(recording), 'rb') as wav:
        rate, channels = wav.getframerate(), wav.getnchannels()
        observed = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype(np.float64).reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        observed = np.interp(np.arange(0,len(observed),rate/16000),np.arange(len(observed)),observed)
    active = np.flatnonzero(abs(reference) > max(100, abs(reference).max(initial=0)*.05))
    if not len(active):
        return dict(acoustic_end_seconds=None, alignment_score=None, alignment_method='silent_source')
    first=max(0,int(active[0])-320)
    last=min(len(reference),int(active[-1])+321)
    template=reference[first:last].copy()
    template-=template.mean()
    n=len(template)
    norm=np.linalg.norm(template)
    if n < 320 or norm < 1e-6 or len(observed)<n:
        raise AlignmentError('Không đủ dữ liệu để đối chiếu audio đầu vào với mic; không chấm PASS/FAIL.')
    size=1 << (len(observed)+n-2).bit_length()
    correlation=np.fft.irfft(np.fft.rfft(observed,size)*np.fft.rfft(template[::-1],size),size)[n-1:len(observed)]
    sums=np.concatenate([[0.],np.cumsum(observed)])
    energy=np.concatenate([[0.],np.cumsum(observed**2)])
    variance=np.maximum(1.,energy[n:]-energy[:-n]-(sums[n:]-sums[:-n])**2/n)
    scores=abs(correlation)/(np.sqrt(variance)*norm)
    index=int(np.argmax(scores))
    score=float(scores[index])
    if score<minimum_score:
        consensus = segment_consensus(reference, observed)
        if consensus is not None:
            return consensus
        consensus = segment_consensus(voice_band(reference), voice_band(observed))
        if consensus is not None:
            consensus.update(alignment_method='microphone_source_band_segment_consensus_v3',
                             alignment_filter='150–4500 Hz smooth; passband 300–3500 Hz')
            return consensus
        # Short speech fragments can be hidden by noise in a longer window.
        # Require more independent votes and tighter timing at the shorter scale.
        for filtered in (False, True):
            a, b = (voice_band(reference), voice_band(observed)) if filtered else (reference, observed)
            consensus = segment_consensus(a, b, window=4000, minimum_segments=3, tolerance=.06)
            if consensus is not None:
                consensus.update(alignment_method='microphone_source_short_segment_consensus_v4',
                                 alignment_filter='voice_band' if filtered else 'none')
                return consensus
        raise AlignmentError(f'Không xác định chắc đoạn audio nguồn trong mic (điểm {score:.3f}); không chấm PASS/FAIL.')
    end=(index-first+len(reference))/16000
    return dict(acoustic_end_seconds=round(end,6),alignment_score=round(score,4),
                alignment_method='microphone_source_normalized_correlation_v1')
