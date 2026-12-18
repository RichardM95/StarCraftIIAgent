"""MD34 key tracks and regional skeletal skinning. Coordinates remain in model space."""
import struct
import numpy as np
from .graph_model import shape


class Reader:
    def __init__(self,b):
        self.b=b
        self.table,n=struct.unpack_from('<II',b,4)
        if not 1<=n<=500000 or self.table+n*16>len(b):
            raise ValueError('Section table')
        self.sections=[struct.unpack_from('<4sIII',b,self.table+i*16) for i in range(n)]
        stops=sorted({v[1] for v in self.sections}|{self.table})
        self.ends=dict(zip(stops,stops[1:]))
        self.m=self.ref(12,b'MODL',140)[0]

    def ref(self,p,tag,size):
        count,index,_=struct.unpack_from('<III',self.b,p)
        if not count:
            return 0,0,0
        if index>=len(self.sections):
            raise ValueError('Section out of bounds')
        t,start,n,version=self.sections[index]
        if t[::-1]!=tag or n<count or start+size*count>self.ends.get(start,0):
            raise ValueError('Unexpected section '+repr(tag))
        return start,count,version

    def array(self,p,tag,dtype):
        dt=np.dtype(dtype)
        start,n,_=self.ref(p,tag,dt.itemsize)
        return np.frombuffer(self.b,dt,n,start)

    def name(self,p):
        return self.array(p,b'CHAR','u1').tobytes().split(b'\0',1)[0].decode('utf8')

    def clips(self):
        p,n,v=self.ref(self.m+16,b'SEQS',92)
        if n and v not in (1,2):
            raise ValueError('Sequence version')
        result=[]
        for i in range(n):
            at=p+i*(96 if v==1 else 92)
            start,end=struct.unpack_from('<II',self.b,at+20)
            result.append(dict(name=self.name(at+8),start=start,end=end,index=i))
        return result

    def tracks(self,clip,*,effects=False):
        groups,n,v=self.ref(self.m+40,b'STG_',24)
        collections,nc,vc=self.ref(self.m+28,b'STC_',204)
        if clip['index']>=n or v!=0 or vc!=4:
            raise ValueError('Missing sequence tracks')
        at=groups+24*clip['index']
        indices=self.array(at+12,b'U32_','<u4')
        if self.name(at)!=clip['name']:
            # Some exports renamed SEQS and STC but retained the old STG
            # label. Never redirect to another group just by matching its name.
            labels=[self.name(collections+int(i)*204) for i in indices if int(i)<nc]
            if (not labels or len(labels)!=len(indices) or
                    any(label not in (clip['name']+'_full',clip['name']+'_TrackSet') for label in labels)):
                raise ValueError('Sequence group name mismatch')
        types={2:(b'SD3V',b'VEC3',('<f4',3)),3:(b'SD4Q',b'QUAT',('<f4',4))}
        if effects:
            types.update({1:(b'SD2V',b'VEC2',('<f4',2)),4:(b'SDCC',b'\x00COL',('u1',4)),
                          5:(b'SDR3',b'REAL','<f4'),7:(b'SDS6',b'I16_','<i2'),
                          8:(b'SDU6',b'U16_','<u2'),10:(b'SDU3',b'U32_','<u4')})
        tracks={}
        for i in indices:
            if int(i)>=nc:
                raise ValueError('Invalid track collection')
            block=collections+int(i)*204
            ids=self.array(block+20,b'U32_','<u4')
            refs=self.array(block+32,b'U32_','<u4')
            for key,ref in zip(ids,refs,strict=True):
                kind,j=divmod(int(ref),65536)
                if kind not in types:
                    continue
                tag,value_tag,dtype=types[kind]
                base,count,ver=self.ref(block+48+12*kind,tag,32)
                if j>=count or ver!=0:
                    raise ValueError('Keyframe record')
                p=base+j*32
                times=self.array(p,b'I32_','<i4')
                values=self.array(p+20,value_tag,dtype)
                if (not len(times) or len(times)!=len(values) or np.any(times[1:]<times[:-1])
                        or not np.isfinite(values).all()):
                    raise ValueError('Keyframe time order')
                tracks[int(key)]=times,values
        return tracks


def sample(track,t,step=False):
    times,values=track
    j=times.searchsorted(t,side='right')
    if j==0 or j==len(times) or step:
        return values[max(0,j-1)]
    a,b=values[j-1],values[j]
    f=(t-int(times[j-1]))/(int(times[j])-int(times[j-1]))
    if len(a)==4:
        dot=float(a@b)
        if dot<0:
            b=-b
        if abs(dot)<.9995:
            theta=np.arccos(abs(dot))
            return (a*np.sin(theta*(1-f))+b*np.sin(theta*f))/np.sin(theta)
    return a*(1-f)+b*f


def transforms(pos,quat,scale):
    x,y,z,w=(quat/np.maximum(np.linalg.norm(quat,axis=1)[:,None],1e-9)).T
    r=np.stack([1-2*y*y-2*z*z,2*(x*y-z*w),2*(x*z+y*w),
                2*(x*y+z*w),1-2*x*x-2*z*z,2*(y*z-x*w),
                2*(x*z-y*w),2*(y*z+x*w),1-2*x*x-2*y*y],axis=1)
    mat=np.zeros((len(pos),4,4))
    mat[:,:3,:3]=r.reshape((-1,3,3))*scale[:,None,:]
    mat[:,:3,3]=pos
    mat[:,3,3]=1
    return mat


class Rig(Reader):
    def __init__(self,raw):
        super().__init__(raw)
        vertices,self.faces,self.names=shape(raw,True)
        self.vertices=vertices.astype('f4')
        m=self.m
        bones,n,_=self.ref(m+80,b'BONE',160)
        self.parents=[]
        self.channels=[]
        self.defaults=[]
        flags=struct.unpack_from('<I',raw,m+96)[0]
        start,size,_=self.ref(m+100,b'U8__',1)
        stride=size//len(vertices)
        weights=2*(flags&0x60).bit_count()
        def field(offset,width,dtype):
            if offset+width*np.dtype(dtype).itemsize>stride:
                raise ValueError('Vertex field bounds')
            return np.ndarray((len(vertices),width),dtype,raw,start+offset,(stride,np.dtype(dtype).itemsize))
        self.weights=field(12,weights,'u1').astype('f4')
        indices=field(12+weights,weights,'u1')
        self.indices=np.zeros_like(indices,dtype='i4')
        if weights:
            self.weights/=np.maximum(self.weights.sum(axis=1)[:,None],1)
        a=12+weights*2+12*bool(flags&128)+4*(flags&0x801f00).bit_count()
        if flags&0x2000:
            self.uv=field(a,2,'<f4').copy()
        elif flags&0x20000:
            self.uv=field(a+8*(flags&0x1e000).bit_count(),2,'<i2').astype('f4')
        else:
            self.uv=np.zeros((len(vertices),2),'f4')
        div=self.ref(m+112,b'DIV_',52)[0]
        region,nr,version=self.ref(div+12,b'REGN',28)
        width={2:28,3:36,4:40,5:48}[version]
        lookup=self.array(m+124,b'U16_','<u2')
        ranges=[]
        for i in range(nr):
            at=region+i*width
            v,count,f,num=struct.unpack_from('<HHII' if width==28 else '<IIII',raw,at+(4 if width==28 else 8))
            first,length=struct.unpack_from('<HH',raw,at+(14 if width==28 else 26))
            zone=slice(v,v+count)
            if not flags&0x2000:
                mul,off=struct.unpack_from('<ff',raw,at+40) if width==48 else (16,0)
                self.uv[zone]=self.uv[zone]*(mul/32768)+off
            if weights and count:
                palette=lookup[first:first+length]
                ids=indices[zone]
                used=self.weights[zone]>0
                if np.any(ids[used]>=len(palette)):
                    raise ValueError('Regional bone lookup')
                self.indices[zone][used]=palette[ids[used]]
            ranges.append((f//3,num//3))
        self.batches=[]
        at,nb,version=self.ref(div+24,b'BAT_',14)
        if version!=1 or not nb:
            raise ValueError('Mesh batches unavailable')
        for i in range(nb):
            region_id,_,_,slot=struct.unpack_from('<4H',raw,at+14*i+4)
            if region_id>=nr:
                raise ValueError('Mesh batch out of bounds')
            self.batches.append((*ranges[region_id],slot))
        if n and (self.indices>=n).any():
            raise ValueError('Bone index')
        rests=[start for tag,start,count,v in self.sections if tag==b'FERI' and count==n and v==0]
        self.inverse=None
        if len(rests)==1 and rests[0]+64*n<=self.ends[rests[0]]:
            self.inverse=np.frombuffer(raw,'<f4',16*n,rests[0]).reshape(n,4,4).transpose(0,2,1)
        for i in range(n):
            p=bones+i*160
            parent=struct.unpack_from('<h',raw,p+20)[0]
            if parent>=n or parent < -1:
                raise ValueError('Unsupported bone hierarchy')
            self.parents.append(parent)
            self.channels.append([struct.unpack_from('<HHI',raw,p+offset) for offset in (24,60,104)])
            self.defaults.append([np.frombuffer(raw,'<f4',size,p+offset+8) for offset,size in ((24,3),(60,4),(104,3))])
        self.order=[]
        seen=set()
        for i in range(n):
            chain=[]
            while i!=-1 and i not in seen:
                if i in chain:
                    raise ValueError('Cyclic bone hierarchy')
                chain.append(i)
                i=self.parents[i]
            self.order.extend(reversed(chain))
            seen.update(chain)

    def external_tracks(self,external,clip):
        tracks=external.tracks(clip)
        bones,count,version=external.ref(external.m+80,b'BONE',160)
        if not count or version!=1:
            raise ValueError('No named M3A bones')
        channels={name:keys for name,keys in zip(self.names,self.channels)}
        result={}
        for i in range(count):
            p=bones+160*i
            name=external.name(p+4)
            if name not in channels:
                continue
            for offset,(_,_,target) in zip((24,60,104),channels[name]):
                key=struct.unpack_from('<I',external.b,p+offset+4)[0]
                if key in tracks and key==target:
                    result[key]=tracks[key]
        if not result:
            raise ValueError('No matching bone names and channel IDs in M3A')
        return result

    def pose(self,tracks,t):
        if not tracks:
            return self.vertices
        if self.inverse is None or not self.weights.shape[1]:
            raise ValueError('No verified skin binding')
        local=[]
        for keys,defaults in zip(self.channels,self.defaults):
            local.append([sample(tracks[k],t,interp==0) if k in tracks else val
                          for (interp,_,k),val in zip(keys,defaults)])
        mat=transforms(*(np.asarray(v) for v in zip(*local)))
        for i in self.order:
            parent=self.parents[i]
            if parent>=0:
                mat[i]=mat[parent]@mat[i]
        skin=(mat@self.inverse).astype('f4')
        out=self.vertices*(1-self.weights.sum(axis=1)[:,None])
        for w,idx in zip(self.weights.T,self.indices.T):
            transform=skin[idx,:3]
            out+=(np.einsum('ijk,ik->ij',transform[:,:,:3],self.vertices)+transform[:,:,3])*w[:,None]
        if not np.isfinite(out).all():
            raise ValueError('Non-finite skin coordinates')
        return out
