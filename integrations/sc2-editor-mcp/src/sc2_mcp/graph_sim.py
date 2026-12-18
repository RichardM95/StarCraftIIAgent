"""Offline MD34 scene simulation in model coordinates, seconds and milliseconds."""
import math
import struct
import numpy as np
from PIL import Image

from .graph_m3 import flattened
from .graph_store import logical

RIB={6:(748,8,52,72,188,208,280,412,436,448,468),
     8:(756,12,72,52,184,220,292,416,436,448,468),
     9:(760,12,72,52,184,220,292,420,440,452,472)}
FLAGS={12:1188,17:1208,18:1208,21:1208,22:1228,23:1228,24:1232}


def records(r,ref,tag,strides,limit=256):
    pos,count,version=r.ref(ref,tag,1)
    if not count:
        return []
    if version not in strides or count>limit:
        raise ValueError(f'Unsupported {tag!r} layout or count')
    stride=strides[version]
    r.ref(ref,tag,stride)
    return [(pos+i*stride,version) for i in range(count)]


def scene_parts(r):
    from .graph_fx import PAR_REF
    base=PAR_REF.get(r.ref(12,b'MODL',140)[2])
    if not base:
        return [],[]
    start=r.m+base
    ribbons=records(r,start+24,b'RIB_',{v:s[0] for v,s in RIB.items()})
    decals=records(r,start+36,b'PROJ',{4:388,5:388})
    return ribbons,decals


def u32(r,p):
    return struct.unpack_from('<I',r.b,p)[0]


def scalar(r,p):
    v=struct.unpack_from('<f',r.b,p)[0]
    if not math.isfinite(v):
        raise ValueError('Non-finite effect field')
    return v


def particle_physics(r,p,v):
    flags=u32(r,p+FLAGS[v])
    at=p+(720 if v==12 else 740 if v==24 else 736)
    return flags,scalar(r,at),scalar(r,at+4)


def colliders(r,tracks,time):
    from .graph_fx import PAR_REF,world_matrix
    base=PAR_REF.get(r.ref(12,b'MODL',140)[2])
    if not base:
        return []
    boxes=[]
    for p,v in records(r,r.m+base+84,b'PHRB',{2:104,4:80}):
        bone=struct.unpack_from('<H',r.b,p+(60 if v==2 else 2))[0]
        for q,sv in records(r,p+(80 if v==2 else 56),b'PHSH',{1:132,3:300}):
            shape=r.b[q+(68 if sv==1 else 64)]
            size=np.abs(np.array(struct.unpack_from('<3f',r.b,q+(120 if sv==1 else 92))))
            if shape not in (0,1,2,3) or not np.isfinite(size).all():
                continue
            if shape==1:
                size[:]=size[0]
            if shape in (2,3):
                size=np.array([size[0],size[0],size[1]+size[0]])
            if size.min()<=0:
                continue
            world=world_matrix(r,bone,tracks,time)@np.frombuffer(r.b,'<f4',16,q).reshape(4,4).T
            if np.isfinite(world).all():
                boxes.append((world[:3,3],np.abs(world[:3,:3])@size))
            if len(boxes)>=64:
                return boxes
    return boxes


def advance(pos,vel,dt,gravity,physics,boxes):
    """Ballistic step, swept bounds and z=0 ground with friction and restitution."""
    flags,bounce,friction=physics
    acc=np.array([0.,0.,-gravity])
    hit=0
    for _ in range(4):
        target=pos+vel*dt+acc*(.5*dt*dt)
        delta=target-pos
        fraction=1.
        axis=-1
        if flags&2 and target[2]<0 and delta[2]<0:
            axis=2
            fraction=max(0.,-pos[2]/delta[2])
        if flags&4:
            for center,half in boxes:
                inv=1./np.where(abs(delta)>1e-10,delta,1e-10)
                a=(center-half-pos)*inv
                b=(center+half-pos)*inv
                near=np.minimum(a,b)
                j=int(near.argmax())
                if 0<=near[j]<fraction and near[j]<=np.maximum(a,b).min():
                    fraction=float(near[j])
                    axis=j
        if axis<0:
            return target,vel+acc*dt,hit
        pos=pos+delta*fraction
        vel=vel+acc*(dt*fraction)
        normal=-vel[axis]*min(1.,max(0.,bounce))
        vel=vel*(1.-min(1.,max(0.,friction)))
        vel[axis]=normal
        pos[axis]-=math.copysign(1e-6,delta[axis])
        if axis==2 and flags&2:
            pos[2]=max(pos[2],0.)
        hit+=1
        dt*=1-fraction
        if dt<1e-6:
            break
    return pos,vel,hit


def material(slots,index):
    for mat,_ in flattened(slots,index):
        for role in ('diffuse','emissive','alpha'):
            layer=mat.get('layers',{}).get(role,{})
            if layer.get('path'):
                extras=[mat['layers'][k] for k in ('emissive','emissive2')
                        if k!=role and mat['layers'].get(k,{}).get('path')]
                return dict(layer,glow=extras,blend=mat.get('blend',0))
    return {}


def ribbon(r,p,v,slots,tracks,t,elapsed,diagnostic=False):
    from .graph_fx import world_matrix,curve
    _,speed,pitch,yaw,gravity,width,color,length,spline,active,flags=RIB[v]
    def get(offset,kind='f'):
        return curve(r,p+offset,kind,tracks)(t)
    if not diagnostic and not get(active,'I')[0]:
        return
    bone=struct.unpack_from('<H',r.b,p)[0]
    layer=material(slots,u32(r,p+4))
    start=world_matrix(r,bone,tracks,t)
    anchors=[start[:3,3]]
    for q,_ in records(r,p+spline,b'SRIB',{0:272},64):
        end=world_matrix(r,u32(r,q+48),tracks,t)
        anchors.append(end[:3,3]+end[:3,:3]@np.array(struct.unpack_from('<3f',r.b,q)))
    u=np.linspace(0,1,13)
    lifetime=max(.001,get(132)[0])
    speed=get(speed)[0]
    span=get(length)[0] or speed*lifetime
    if len(anchors)>1 and np.linalg.norm(anchors[-1]-anchors[0])>1e-5:
        pts=np.stack([np.interp(u,np.linspace(0,1,len(anchors)),a) for a in np.array(anchors).T],axis=1)
    else:
        a,b=get(pitch)[0],get(yaw)[0]
        vector=start[:3,:3]@np.array([math.cos(a)*math.cos(b),math.cos(a)*math.sin(b),math.sin(a)])
        pts=anchors[0]+u[:,None]*span*vector
        pts[:,2]-=.5*scalar(r,p+gravity)*(u*lifetime)**2
    if u32(r,p+flags)&2:
        pts[:,2]=np.maximum(0.,pts[:,2])
    widths=np.abs(np.interp(u,[0,.5,1],get(width,'3f')))
    colors=np.stack([get(color+i*20,'4B')[[2,1,0,3]]/255 for i in range(3)])
    if not widths.max() or not np.isfinite(pts).all():
        return
    return 'ribbon',pts,widths,colors,layer


def projector(r,p,v,slots,tracks,t,elapsed,diagnostic=False):
    from .graph_fx import world_matrix,curve
    def get(offset,kind='f'):
        return curve(r,p+offset,kind,tracks)(t)
    if not diagnostic and not get(352,'I')[0]:
        return
    if u32(r,p)!=1:
        raise ValueError('Unsupported projection shape')
    layer=material(slots,u32(r,p+8))
    world=world_matrix(r,u32(r,p+4),tracks,t)
    x0,x1,y0,y1=(get(i)[0] for i in (228,248,268,288))
    theta=get(88)[0]
    c,s=math.cos(theta),math.sin(theta)
    quads=np.array([[x0,y0,0],[x1,y0,0],[x1,y1,0],[x0,y1,0]])
    quads=quads@np.array([[c,s,0],[-s,c,0],[0,0,1]])+get(12,'3f')
    pts=quads@world[:3,:3].T+world[:3,3]
    pts[:,2]=0.
    attack,hold,decay=(max(0.,scalar(r,p+i)) for i in (324,332,340))
    initial,mid,end=(scalar(r,p+i) for i in (312,316,320))
    opacity=mid
    if attack>elapsed:
        opacity=initial+(mid-initial)*elapsed/attack
    elif decay and hold and elapsed>attack+hold:
        opacity=mid+(end-mid)*min(1.,(elapsed-attack-hold)/decay)
    if not np.isfinite(pts).all():
        raise ValueError('Invalid projector coordinates')
    return 'projector',pts,None,np.array([1.,1.,1.,opacity]),layer

def paint(image,parts,view,center,scale,images,fx,i):
    from .graph_fx import layer_state
    width=image.width
    for kind,points,sizes,colors,layer in parts:
        path=logical(layer.get('path') or '')
        src=images.get(path)
        if src is None:
            continue
        xy=((points@view-center)[:,:2]*scale*[1,-1]+1)*width*.5
        curves=fx.layers.get(layer.get('section'),{})
        uv,angle,tint,bias=layer_state(curves,fx.times[i])
        tex=np.asarray(src)
        if kind=='ribbon':
            tangent=np.gradient(xy,axis=0)
            perp=np.stack([-tangent[:,1],tangent[:,0]],axis=1)
            perp/=np.maximum(1e-8,np.linalg.norm(perp,axis=1)[:,None])
            edge=perp*sizes[:,None]*scale*width*.25
            strips=list(zip((xy-edge)[:-1],(xy-edge)[1:],(xy+edge)[1:],(xy+edge)[:-1]))
        else:
            strips=[xy]
        glow=[]
        for item in layer.get('glow',[]):
            im=images.get(logical(item['path']))
            if im is not None:
                params=layer_state(fx.layers.get(item.get('section'),{}),fx.times[i])
                glow.append((np.asarray(im),params))
        for j,quad in enumerate(strips):
            q=np.asarray(quad)
            x,y=np.clip(np.floor(q.min(axis=0)),0,width).astype(int)
            x1,y1=np.clip(np.ceil(q.max(axis=0)),0,width).astype(int)
            if x>=x1 or y>=y1:
                continue
            mat=np.stack([q[1]-q[0],q[3]-q[0]],axis=1)
            det=np.linalg.det(mat)
            if abs(det)<1e-5:
                continue
            yy,xx=np.mgrid[y:y1,x:x1]
            local=(np.stack([xx,yy],axis=-1)+.5-q[0])@np.linalg.inv(mat).T
            inside=((local>=0)&(local<=1)).all(axis=2)
            u=(j+local[:,:,0])/len(strips)
            v=local[:,:,1]
            if kind=='ribbon':
                f=np.clip(u*2,0,2)
                color=colors[0]*np.maximum(0,1-f[:,:,None])+colors[1]*(1-abs(f[:,:,None]-1))+colors[2]*np.maximum(0,f[:,:,None]-1)
            else:
                color=colors
            c,s=math.cos(angle),math.sin(angle)
            a,b=u*uv[0]-.5,v*uv[1]-.5
            tx=((a*c-b*s+.5+uv[2])*tex.shape[1]).astype(int)%tex.shape[1]
            ty=((a*s+b*c+.5+uv[3])*tex.shape[0]).astype(int)%tex.shape[0]
            rgba=tex[ty,tx]*color*tint
            rgba[:,:,:3]+=bias*255
            rgba[:,:,3]*=inside
            if np.all(tex[:,:,3]==255):
                rgba[:,:,3]*=np.clip(rgba[:,:,:3].max(axis=2)/255,0,1)
            for pixels,(transform,rot,gain,add) in glow:
                du,dv=u*transform[0]-.5,v*transform[1]-.5
                cx,sx=math.cos(rot),math.sin(rot)
                gx=((du*cx-dv*sx+.5+transform[2])*pixels.shape[1]).astype(int)%pixels.shape[1]
                gy=((du*sx+dv*cx+.5+transform[3])*pixels.shape[0]).astype(int)%pixels.shape[0]
                emission=pixels[gy,gx]*gain
                rgba[:,:,:3]+=emission[:,:,:3]+255*add
                rgba[:,:,3]=np.maximum(rgba[:,:,3],emission[:,:,:3].max(axis=2)*inside*color[...,3])
            if layer.get('blend') in (2,3):
                base=np.asarray(image.crop((x,y,x1,y1)),dtype=float)
                value=np.clip(base+rgba[:,:,:3]*np.clip(rgba[:,:,3:4]/255,0,1),0,255)
                image.paste(Image.fromarray(value.astype('u1')),(int(x),int(y)))
                continue
            patch=Image.fromarray(np.clip(rgba,0,255).astype('u1'))
            image.paste(patch,(int(x),int(y)),patch)


def volume(image,rig,slots,points,view,center,scale,fx,i):
    """Orthographic absorption through the current volume mesh's oriented box."""
    for start,n,idx in rig.batches:
        mat=slots[idx]
        if mat['family']!='VOL_':
            continue
        density=mat['density']
        if fx and idx in fx.density:
            density=fx.density[idx](fx.times[i])[0]
        if density<=0:
            continue
        coords=points[np.unique(rig.faces[start:start+n])]
        lo,hi=coords.min(axis=0),coords.max(axis=0)
        origin=(lo+hi)*.5
        extent=(hi-lo)*.5
        if extent.min()<=1e-7:
            continue
        # Slab intersections for parallel camera rays through the model box.
        w=image.width
        line=(np.arange(w,dtype='f4')+.5)*2/w-1
        near=np.full((w,w),-np.inf,dtype='f4')
        far=-near
        for k in range(3):
            base=(line[None,:]*view[k,0]-line[:,None]*view[k,1])/scale+(view@center)[k]-origin[k]
            dz=view[k,2] or 1e-12
            a,b=(-extent[k]-base)/dz,(extent[k]-base)/dz
            near=np.maximum(near,np.minimum(a,b))
            far=np.minimum(far,np.maximum(a,b))
        opacity=1-np.exp(-density*np.maximum(0.,far-near))
        mask=Image.fromarray(np.uint8(opacity*255))
        image.paste((168,185,202),(0,0,w,w),mask)
    return image
