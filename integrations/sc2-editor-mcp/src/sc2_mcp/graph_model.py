"""Bounded MD34 bind-pose previews. Unsupported vertex layouts never yield inferred links."""
from contextlib import closing
import sqlite3
import struct
from .assets_model import inspect_model
from .errors import SC2Error
from .graph_store import logical


def shape(raw, mesh=False):
    if raw[:4]!=b'43DM':
        raise ValueError('Unsupported signature')
    table,n=struct.unpack_from('<II',raw,4)
    if not 1<=n<=500000 or table+n*16>len(raw):
        raise ValueError('Invalid section table')
    def ref(at,expected,strides):
        count,i,flags=struct.unpack_from('<III',raw,at)
        if count==0:
            return 0,0,0
        if i>=n:
            raise ValueError('Invalid reference')
        tag,start,total,v=struct.unpack_from('<4sIII',raw,table+16*i)
        size=strides.get(v)
        if tag[::-1]!=expected or not size or count>total or start+count*size>table:
            raise ValueError('Unsupported section '+str(expected))
        return start,count,size
    m,_,_=ref(12,b'MODL',{20:748,21:760,23:784,24:796,25:808,26:820,28:844,29:856,30:868})
    if not m:
        raise ValueError('No model')
    bones,count,stride=ref(m+80,b'BONE',{1:160})
    if count>16384:
        raise ValueError('Bone budget')
    names=[]
    for i in range(count):
        p,k,_=ref(bones+stride*i+4,b'CHAR',{0:1})
        if k>1024:
            raise ValueError('Bone name budget')
        names.append(raw[p:p+k].rstrip(b'\0').decode('utf8'))
    if not mesh:
        return names
    import numpy as np
    flags=struct.unpack_from('<I',raw,m+96)[0]
    start,size,_=ref(m+100,b'U8__',{0:1})
    div,divs,_=ref(m+112,b'DIV_',{2:52})
    if not flags&1 or not divs or not size:
        raise ValueError('No static mesh')
    faces,nf,_=ref(div,b'U16_',{0:2})
    regions,nr,width=ref(div+12,b'REGN',{2:28,3:36,4:40,5:48})
    if not nr or nr>4096 or nf>1500000:
        raise ValueError('Unsupported region or face count')
    ranges=[struct.unpack_from('<HHII' if width==28 else '<IIII',raw,regions+i*width+(4 if width==28 else 8)) for i in range(nr)]
    nv=max(v+c for v,c,_,_ in ranges)
    stride = (12 + 4*(flags & 0x739e1f60).bit_count()
              + 8*(flags & 0x1e000).bit_count() + 12*(flags & 0xc600080).bit_count())
    if not nv or nv>500000 or not 0<=size-nv*stride<16:
        raise ValueError('Unsupported vertex stride')
    points=np.ndarray((nv,3),dtype='<f4',buffer=raw,offset=start,strides=(stride,4)).astype(float)
    if not np.isfinite(points).all() or np.abs(points).max()>1e7:
        raise ValueError('Invalid vertex coordinates')
    parts=[]
    total=0
    for first,num,f,k in ranges:
        total+=k
        if f+k>nf or k%3 or total>nf:
            raise ValueError('Face bounds')
        idx=np.frombuffer(raw,'<u2',k,faces+2*f).astype(int)
        if k and idx.max()>=num:
            if idx.min()<first or idx.max()>=first+num:
                raise ValueError('Invalid region indices')
        else:
            idx+=first
        parts.append(idx.reshape((-1,3)))
    return points,np.concatenate(parts),names


def render(raw,output):
    import numpy as np
    from PIL import Image,ImageDraw
    vertices,indices,names=shape(raw,True)
    if not len(indices):
        raise ValueError('No triangles')
    eye=np.array([.57,-.76,.31])
    eye/=np.linalg.norm(eye)
    right=np.cross([0,0,1],eye)
    right/=np.linalg.norm(right)
    screen=vertices@np.array([right,np.cross(right,eye),eye]).T
    uv=screen[:,:2]
    extent=np.ptp(uv,axis=0).max()
    if extent<1e-7:
        raise ValueError('Degenerate bounds')
    uv=(uv-(uv.max(axis=0)+uv.min(axis=0))/2)*(1360/extent)+768
    tris=screen[indices]
    normal=np.cross(tris[:,1]-tris[:,0],tris[:,2]-tris[:,0])
    normal/=np.maximum(np.linalg.norm(normal,axis=1)[:,None],1e-9)
    light=np.abs(normal@np.array([-.44,-.57,.69]))
    image=Image.new('RGB',(1536,1536),(23,29,39))
    draw=ImageDraw.Draw(image)
    colors=(np.array([38,53,71])+light[:,None]*[164,177,180]).astype(int).tolist()
    for i in tris[:,:,2].mean(axis=1).argsort():
        draw.polygon(uv[indices[i]].flatten().tolist(),fill=tuple(colors[i]))
    image.resize((768,768),Image.Resampling.LANCZOS).save(output,format='PNG')
    return dict(vertices=len(vertices),triangles=len(indices),bones=names,view='untextured_static_geometry')


def model_record(file):
    try:
        result=inspect_model(file,graph_padding=True)
        try:
            result['bones']=shape(file.read_bytes())
        except (struct.error,ValueError) as exc:
            result['geometry_issue']=str(exc)
        return result
    except (SC2Error,ValueError,struct.error,OSError) as exc:
        return dict(status='unknown',reason=str(exc),textures=[])


def model_edges(record,source):
    for value in record.get('textures',[]):
        yield 'asset:'+logical(source),'asset:'+logical(value),'model_texture','LAYR',str(record.get('path',source))


def remember_official(path,row,result,generation):
    if row['origin']!='official' or row['kind']!='model':
        return
    with closing(sqlite3.connect(path,timeout=10)) as db:
        db.execute('''create table if not exists official_links(
          generation text, component text, source text, target text, type text, evidence text,file text)''')
        db.execute('create index if not exists src on official_links(source)')
        db.execute('create index if not exists dst on official_links(target)')
        db.execute('delete from official_links where file=?',(row['virtual_path'],))
        db.executemany('insert into official_links values(?,?,?,?,?,?,?)',
            ((generation,row['component'],src,t,kind,field,row['virtual_path'])
             for src,t,kind,field,_ in model_edges(result,row['logical_path'])))
        db.commit()
