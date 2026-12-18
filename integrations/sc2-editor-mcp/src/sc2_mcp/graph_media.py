"""Offline previews, bounded decoding and content-addressed local features."""
from pathlib import Path
import json
import os
import re
import struct
import subprocess
import tempfile
from xml.etree import ElementTree as ET
from .errors import SC2Error
from .graph_model import model_record, render


def decode(src,dest,audio):
    from imageio_ffmpeg import get_ffmpeg_exe
    command=[get_ffmpeg_exe(),'-nostdin','-hide_banner','-protocol_whitelist','file',
             '-threads','2','-max_alloc','134217728','-f','wav' if src.suffix=='.wav' else 'ogg',
             '-i',str(src)]
    if audio:
        command+=['-map','0:a:0','-t','30','-ac','2','-ar','44100','-c:a','pcm_s16le']
    else:
        command+=['-map','0:v:0','-frames:v','1','-vf','scale=1024:720:force_original_aspect_ratio=decrease']
    proc=subprocess.run([*command,'-y',str(dest)],capture_output=True,timeout=45)
    log=proc.stderr.decode('utf8','replace')
    if proc.returncode or not dest.is_file() or not dest.stat().st_size:
        raise SC2Error('preview_decode_failed',log[-700:])
    duration=re.search(r'Duration: (\d+):(\d+):([\d.]+)',log)
    result={'preview_seconds_limit':30} if audio else {'frame':0}
    if duration:
        h,m,s=map(float,duration.groups())
        result['seconds']=h*3600+m*60+s
    stream=next((l for l in log.splitlines() if ('Audio:' if audio else 'Video:') in l),'')
    result['stream']=stream.strip()
    if audio:
        rate=re.search(r'(\d+) Hz, ([^,]+)',stream)
        if rate:
            result.update(sample_rate=int(rate[1]),channels=rate[2])
    else:
        size=re.search(r'(\d{2,5})x(\d{2,5})',stream)
        if size:
            result.update(width=int(size[1]),height=int(size[2]))
    return result


def media(directory,data,row,key):
    ext='.'+row['extension']
    manifest=directory/(key+'.json')
    if manifest.exists():
        old=json.loads(manifest.read_text('utf8'))
        if 'path' not in old or Path(old['path']).is_file():
            return dict(old,cache_hit=True)
    with tempfile.TemporaryDirectory(dir=directory) as folder:
        src=Path(folder)/('input'+ext)
        src.write_bytes(data)
        target=None
        if ext in ('.ogg','.wav','.ogv'):
            target=Path(folder)/('out.png' if ext=='.ogv' else 'out.wav')
            result=decode(src,target,ext!='.ogv')
        elif ext in ('.m3','.m3a'):
            result=model_record(src)
            result.pop('path',None)
            if ext=='.m3':
                try:
                    output=Path(folder)/'out.png'
                    result.update(render(data,output))
                    target=output
                except (ValueError,IndexError,OverflowError,struct.error) as exc:
                    result['geometry_issue']=str(exc)
        elif ext in ('.sc2style','.sc2layout'):
            root=ET.fromstring(data)
            fields=[{'tag':e.tag,'name':e.get('name'),'type':e.get('type')} for e in root.iter() if e.get('name')]
            refs=sorted({v for e in root.iter() for v in e.attrib.values()
                         if v.lower().endswith(('.dds','.tga','.m3','.ogg','.sc2layout'))})
            result=dict(elements=fields[:200],references=refs[:200],truncated=max(len(refs),len(fields))>200)
        else:
            raise SC2Error('unsupported_preview','No decoder for '+ext)
        if target:
            dest=directory/(key+target.suffix)
            os.replace(target,dest)
            result['path']=str(dest)
        tmp=Path(folder)/'meta.json'
        tmp.write_text(json.dumps(result),'utf8')
        os.replace(tmp,manifest)
        return dict(result,cache_hit=False)
