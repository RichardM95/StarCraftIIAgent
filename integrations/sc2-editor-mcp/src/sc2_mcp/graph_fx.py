"""Bounded MD34 particle and layer previews. No game-side execution."""
import math
import struct

import numpy as np
from PIL import Image

from .graph_m3 import flattened
from .graph_rig import sample, transforms
from .graph_store import logical
from . import graph_sim as sim

# Section strides and field offsets in the shipped MD34 versions.
PAR_SIZE={12:1316,17:1460,18:1464,21:1464,22:1484,23:1492,24:1496}
PAR_REF={23:396,25:408,26:420,28:432,29:444}
LAY_SIZE={22:356,24:436,25:468,26:464}


def curve(reader,p,kind,tracks):
    interpolation,_,key=struct.unpack_from('<HHI',reader.b,p)
    value=struct.unpack_from('<'+kind,reader.b,p+8)
    default=np.asarray(value,dtype=float)
    track=tracks.get(key)
    if not np.isfinite(default).all():
        raise ValueError('Non-finite FX default')
    if track is None:
        return lambda t:default
    times,values=track
    values=values.astype(float).reshape(len(times),-1)
    if values.shape[1]!=len(default):
        raise ValueError('FX key dimension mismatch')
    def evaluate(t):
        j=times.searchsorted(t,side='right')
        if not interpolation or j==0 or j==len(times) or kind in ('h','H'):
            return values[max(0,j-1)]
        f=(t-int(times[j-1]))/(int(times[j])-int(times[j-1]))
        return values[j-1]*(1-f)+values[j]*f
    return evaluate


def emitters(reader):
    version=reader.ref(12,b'MODL',140)[2]
    if version not in PAR_REF:
        return []
    p,n,v=reader.ref(reader.m+PAR_REF[version],b'PAR_',1)
    if not n:
        return []
    if v not in PAR_SIZE or n>512:
        raise ValueError('Particle version or count')
    stride=PAR_SIZE[v]
    reader.ref(reader.m+PAR_REF[version],b'PAR_',stride)
    return [(p+i*stride,v) for i in range(n)]


def layer_curves(r,layer,tracks):
    idx=layer.get('section')
    if idx is None:
        return {}
    tag,p,n,v=r.sections[idx]
    if tag!=b'RYAL' or v not in LAY_SIZE or not n or p+LAY_SIZE[v]>r.ends.get(p,0):
        raise ValueError('Layer animation bounds')
    shift=0 if v==22 else 8
    result={}
    for name,offset,kind in [('color',16,'4B'),('gain',48,'f'),('add',68,'f'),
                             ('frame',164+shift,'H'),('offset',180+shift,'2f'),
                             ('angle',208+shift,'3f'),('tile',244+shift,'2f'),
                             ('brightness',312+shift,'f')]:
        key=struct.unpack_from('<I',r.b,p+offset+4)[0]
        if key in tracks:
            result[name]=curve(r,p+offset,kind,tracks)
    if 'frame' in result:
        result['grid']=struct.unpack_from('<II',r.b,p+156+shift)
    return result


def layer_state(curves,t):
    tile=curves['tile'](t) if 'tile' in curves else np.ones(2)
    offset=curves['offset'](t) if 'offset' in curves else np.zeros(2)
    angle=curves['angle'](t)[2] if 'angle' in curves else 0.
    if 'frame' in curves:
        rows,cols=curves['grid']
        if 0<rows<=256 and 0<cols<=256:
            cell=int(curves['frame'](t)[0])%(rows*cols)
            tile=tile/[cols,rows]
            offset=offset+[cell%cols/cols,(cell//cols)/rows]
    tint=curves['color'](t)[[2,1,0,3]]/255 if 'color' in curves else np.ones(4)
    for key in ('gain','brightness'):
        if key in curves:
            tint[:3]*=curves[key](t)[0]
    add=curves['add'](t)[0] if 'add' in curves else 0.
    return (*tile,*offset),float(angle),tuple(tint),float(add)


def world_matrix(reader,bone,tracks,time):
    start,n,v=reader.ref(reader.m+80,b'BONE',160)
    chain=[]
    while bone>=0:
        if v!=1 or bone>=n or bone in chain or len(chain)>=256:
            raise ValueError('Invalid particle bone')
        chain.append(bone)
        bone=struct.unpack_from('<h',reader.b,start+160*bone+20)[0]
    world=np.eye(4)
    for i in reversed(chain):
        fields=[]
        for off,width in ((24,3),(60,4),(104,3)):
            p=start+160*i+off
            interp,_,key=struct.unpack_from('<HHI',reader.b,p)
            val=sample(tracks[key],time,interp==0) if key in tracks else struct.unpack_from('<'+'f'*width,reader.b,p+8)
            fields.append(np.asarray([val],dtype=float))
        world=world@transforms(*fields)[0]
    return world


def emission(reader,system,slots,tracks,times,seed,budget,scene=None,state=None):
    p,v=system
    bone,slot=struct.unpack_from('<II',reader.b,p)
    modern=v!=12
    delta=8 if v==24 else 4 if modern else 0
    tail=20 if v==24 else 16 if modern else 0
    speed=curve(reader,p+(12 if modern else 8),'f',tracks)
    life=curve(reader,p+132,'f',tracks)
    rate=curve(reader,p+396+delta,'f',tracks)
    burst=curve(reader,p+684+tail,'h',tracks)
    burst_keys=tracks.get(sim.u32(reader,p+684+tail+4))
    radius=curve(reader,p+492+delta,'f',tracks)
    size=curve(reader,p+(220 if modern else 208),'3f',tracks)
    angles=[curve(reader,p+i,'f',tracks) for i in (52,72,92,112)]
    colors=[curve(reader,p+i+(12 if modern else 0),'4B',tracks) for i in (280,300,320)]
    gravity=struct.unpack_from('<f',reader.b,p+(184 if modern else 188))[0]
    cols,rows=struct.unpack_from('<HH',reader.b,p+708+tail)
    if not 1<=cols<=64 or not 1<=rows<=64:
        rows=cols=1
    maximum=min(budget,struct.unpack_from('<I',reader.b,p+392+delta)[0] or budget)
    mat=next((m for m,_ in flattened(slots,slot) if m['family']=='MAT_'),None)
    if not mat:
        return
    layers=mat['layers']
    layer=next((layers[k] for k in ('diffuse','emissive','alpha') if layers.get(k,{}).get('path')),None)
    if not layer:
        return
    path=logical(layer['path'])
    rng=np.random.default_rng(seed)
    carry=0.
    last=times[0]
    physics=sim.particle_physics(reader,p,v)
    live=[] if state is None else state
    for index,t in enumerate(times):
        dt=(times[1]-times[0] if index==0 and len(times)>1 else t-last)/1000
        carry+=max(0.,rate(t)[0])*dt
        if index==0 and scene and scene.birth and 0<carry<1 and not live and not burst(t)[0]:
            scene.first_emission=True
            carry=1.
        count=int(carry)
        carry-=count
        # Preserve short authored bursts even when no output frame falls on the key.
        if index==0:
            count+=max(0,int(burst(t)[0]))
        elif burst_keys is not None:
            keys,values=burst_keys
            for k in range(keys.searchsorted(last,'right'),keys.searchsorted(t,'right')):
                if values[k]>0 and (not k or values[k]>values[k-1]):
                    count+=int(values[k])
        last=t
        live[:]=[x for x in live if (t-x[0])*.001<x[1]]
        for entry in live:
            if physics[0]&6 and scene:
                entry[2],entry[3],hits=sim.advance(entry[2],entry[3],dt,gravity,physics,scene.boxes)
                scene.collisions+=hits
        count=min(count,maximum-len(live))
        if count>0:
            world=world_matrix(reader,bone,tracks,t)
            ax,ay,sx,sy=(c(t)[0] for c in angles)
            for j in range(count):
                a,b=ax+sx*rng.uniform(-1,1),ay+sy*rng.uniform(-1,1)
                direction=np.array([math.cos(a)*math.sin(b),math.sin(a)*math.sin(b),math.cos(b)])
                loc=world[:3,3]+radius(t)[0]*rng.uniform(-1,1,3)
                vel=world[:3,:3]@direction*speed(t)[0]
                live.append([t,max(.001,life(t)[0]),loc,vel])
        palette=np.asarray([c(t)[[2,1,0,3]] for c in colors])/255
        sizes=size(t)
        for birth,ttl,loc,vel in live:
            age=(t-birth)*.001
            fraction=age/ttl
            k=int(fraction>=.5)
            blend=2*fraction-k
            color=palette[k]*(1-blend)+palette[k+1]*blend
            diameter=abs(sizes[k]*(1-blend)+sizes[k+1]*blend)
            if color[3]<=0 or diameter<=0:
                continue
            pos=loc if physics[0]&6 and scene else loc+vel*age+[0,0,-.5*gravity*age*age]
            yield index,(pos,diameter,path,color,cols,rows,int(fraction*cols*rows))


class Effects:
    def __init__(self,r,slots,tracks,times,systems,clip=None,parts=None,standalone=False,effect_activation=None):
        self.birth=bool(clip and clip['name'].lower().startswith('birth'))
        self.first_emission=False
        self.collisions=0
        self.boxes=[]
        self.preroll=None
        self.carried=0
        self.density={}
        self.diagnostic_parts=False
        self.parts=[[] for _ in times]
        self.ribbons,self.projectors=parts or ([],[])
        if clip and any(sim.particle_physics(r,p,v)[0]&4 for p,v in systems):
            self.boxes=sim.colliders(r,tracks,times[0])
        if clip and any(m['family']=='VOL_' for m in slots):
            pos,n,ver=r.ref(r.m+360,b'VOL_',84)
            if ver==0:
                for idx,m in enumerate(slots):
                    if m['family']=='VOL_':
                        for j in range(n):
                            if r.name(pos+84*j)==m['name']:
                                self.density[idx]=curve(r,pos+84*j+20,'f',tracks)
        # Timed overrides represent an explicitly supplied external controller.
        # They only affect ribbon/projector enable bits, never material alpha.
        self.activation_source='authored'
        schedule=effect_activation if isinstance(effect_activation,list) else []
        if schedule:
            self.activation_source='external'
        elif effect_activation=='actor':
            self.activation_source='actor_lifetime'
        self.enabled=[]
        for i,t in enumerate(times):
            elapsed=t-times[0]
            active=True if effect_activation=='actor' else None
            for step in schedule:
                if step['ms']>elapsed:
                    break
                active=step['active']
            self.enabled.append(active)
            if active is False:
                continue
            for group,func in ((self.ribbons,sim.ribbon),(self.projectors,sim.projector)):
                for p,v in group[:64]:
                    part=func(r,p,v,slots,tracks,t,elapsed*.001,active is True)
                    if part:
                        self.parts[i].append(part)
        if standalone and not any(self.parts) and effect_activation in (None,'diagnostic'):
            for i,t in enumerate(times):
                for group,func in ((self.ribbons,sim.ribbon),(self.projectors,sim.projector)):
                    for p,v in group[:64]:
                        part=func(r,p,v,slots,tracks,t,(t-times[0])*.001,True)
                        if part:
                            self.parts[i].append(part)
                            self.diagnostic_parts=True
                            self.activation_source='diagnostic'
        self.times=times
        self.layers={}
        for slot in slots:
            for layer in slot.get('layers',{}).values():
                curves=layer_curves(r,layer,tracks)
                if curves:
                    self.layers[layer['section']]=curves
        self.sprites=[[] for _ in times]
        self.systems=len(systems)
        self.limited=len(systems)>64
        previous=None
        if systems and clip and clip['name'].casefold().startswith('death'):
            previous=next((c for c in r.clips() if c['name'].casefold()=='stand'),None)
            if previous:
                self.preroll=previous['name']
                prev_tracks=r.tracks(previous,effects=True)
                warm=np.linspace(max(previous['start'],previous['end']-2000),previous['end'],49)
        for seed,system in enumerate(systems[:64]):
            live=[]
            if previous:
                for _ in emission(r,system,slots,prev_tracks,warm,seed,max(1,256//len(systems)),self,live):
                    pass
                for particle in live:
                    particle[0]+=times[0]-previous['end']
                self.carried+=len(live)
            for i,particle in emission(r,system,slots,tracks,times,seed,max(1,256//len(systems)),self,live):
                self.sprites[i].append(particle)
        self.count=sum(map(len,self.sprites))
        self.paths=sorted({s[2] for group in self.sprites for s in group})

    def overlay(self,image,i,view,center,scale,images):
        sim.paint(image,self.parts[i],view,center,scale,images,self,i)
        width=image.width
        for pos,size,path,tint,cols,rows,cell in self.sprites[i]:
            if path not in images:
                continue
            src=images[path]
            if rows*cols>1:
                x,y=cell%cols,cell//cols
                w,h=src.size
                src=src.crop((w*x//cols,h*y//rows,w*(x+1)//cols,h*(y+1)//rows))
            x,y,_=(pos@view-center)*scale
            pixels=min(width,max(1,round(size*scale*width*.5)))
            left=round((1+x)*width*.5-pixels*.5)
            top=round((1-y)*width*.5-pixels*.5)
            if left>=width or top>=width or left+pixels<=0 or top+pixels<=0:
                continue
            sprite=src.resize((pixels,pixels),Image.Resampling.BILINEAR)
            rgba=np.asarray(sprite)*tint.astype('f4')
            if np.all(np.asarray(sprite)[:,:,3]==255):
                rgba[:,:,3]*=rgba[:,:,:3].max(axis=2)/255
            sprite=Image.fromarray(np.clip(rgba,0,255).astype('u1'))
            image.paste(sprite,(left,top),sprite)
        return image

    def standalone(self,images,size):
        points=[(s[0],s[1]) for group in self.sprites for s in group if s[2] in images]
        for group in self.parts:
            for kind,coords,widths,_,layer in group:
                if logical(layer.get('path') or '') in images:
                    points.extend((p,float(max(widths)) if widths is not None else 0.) for p in coords)
        if not points:
            raise ValueError('No visible textured particle emissions in sampled interval')
        view=np.array([[.84,-.18,.51],[.54,.28,-.79],[0,.94,.34]])
        coords=np.asarray([p for p,_ in points])@view
        radius=np.asarray([s for _,s in points])[:,None]*.5
        lo=(coords-radius).min(axis=0)
        hi=(coords+radius).max(axis=0)
        for i in range(len(self.times)):
            image=Image.new('RGB',(size,size),(18,23,34))
            yield self.overlay(image,i,view,(lo+hi)*.5,1.75/max(max((hi-lo)[:2]),1e-6),images)
