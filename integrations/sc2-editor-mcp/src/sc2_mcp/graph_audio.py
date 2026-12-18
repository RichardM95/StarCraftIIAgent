"""Short offline previews from indexed local audio, without playback side effects."""
import hashlib
import io
import subprocess
import wave
import os
import uuid

import numpy as np

from .errors import SC2Error


RATE=24000


def decode(data,seconds):
    from imageio_ffmpeg import get_ffmpeg_exe
    if data[:4] not in (b'RIFF',b'OggS') and data[:3]!=b'ID3' and data[:1]!=b'\xff':
        raise ValueError('Unsupported sound container')
    stream=subprocess.run([get_ffmpeg_exe(),'-loglevel','error','-protocol_whitelist','pipe',
                           '-i','pipe:0','-t',str(seconds),'-ac','1','-ar',str(RATE),
                           '-f','s16le','pipe:1'],input=data,capture_output=True,
                          timeout=12,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    return np.frombuffer(stream.stdout,dtype='<i2').astype(float)


def envelope(curve,times):
    if not curve:
        return 0.
    timescale,values=np.array(curve['points']).T
    return np.interp(times,timescale,values)


def mix(directory,world,until,lookup):
    """First readable variation, pitch in semitones, gain in dB, linear envelope approximation."""
    if not 0<until<=30000 or len(world['audio'])>32:
        raise SC2Error('actor_budget','Audio preview requires 1–30000 ms and at most 32 cues')
    result=np.zeros(until*RATE//1000)
    used=0
    cache={}
    for cue in world['audio']:
        start=cue['start_ms']*RATE//1000
        stop=min(until,cue.get('end_ms',until))*RATE//1000
        if start>=stop:
            continue
        for asset in cue['assets'][:4]:
            if asset not in cache:
                if len(cache)>=32:
                    raise SC2Error('actor_budget','Sound asset lookup limit')
                try:
                    data=lookup(asset)
                    cache[asset]=decode(data,min(60,until/500)) if data else None
                except (ValueError,OSError,subprocess.SubprocessError):
                    cache[asset]=None
            pcm=cache[asset]
            if pcm is None or not len(pcm):
                continue
            times=np.arange(start,stop)*1000/RATE
            curves=cue['curves']
            pitch=np.clip(envelope(curves.get('SoundSetPitch'),times),-36,36)
            gain=np.clip(envelope(curves.get('SoundSetVolume'),times),-96,12)
            step=np.broadcast_to(2.**(pitch/12),times.shape)
            indices=np.cumsum(step)-step
            audio=np.interp(indices,np.arange(len(pcm)),pcm,right=0)
            result[start:stop]+=audio*10**(gain/20)
            cue['selected']=asset
            used+=1
            break
        else:
            cue['mix_status']='missing_or_unsupported'
    if not used:
        return dict(mixed=0)
    # Preserve relative dynamics when several cues overlap.
    peak=float(np.abs(result).max())
    gain=min(1.,32760/max(1.,peak))
    result*=gain
    stream=io.BytesIO()
    with wave.open(stream,'wb') as wav:
        wav.setparams((1,2,RATE,0,'NONE',''))
        wav.writeframes(np.clip(result,-32768,32767).astype('<i2').tobytes())
    raw=stream.getvalue()
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/(hashlib.sha256(raw).hexdigest()+'.wav')
    tmp=directory/(uuid.uuid4().hex+'.tmp')
    try:
        tmp.write_bytes(raw)
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(path=str(path),mixed=used,duration_ms=until,peak=float(np.abs(result).max()),
                input_peak=peak,output_gain=gain,
                rate=RATE,envelope='linear_approximation')
