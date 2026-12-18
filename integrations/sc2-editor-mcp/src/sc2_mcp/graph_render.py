"""Offscreen, frame-accurate M3 preview rendering. No editor or game process."""
from contextlib import ExitStack
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from PIL import Image
from .graph_m3 import flattened
from .graph_rig import Rig,Reader
from . import graph_sim as sim
from .graph_fx import Effects, emitters, layer_state
from .graph_model import model_record
from .graph_store import native_reader, logical, identity
from .assets import _safe
from .errors import SC2Error
from .casc import _check_cancel, _progress

VERT = """#version 330
in vec3 point;
in vec3 norm;
in vec2 uv;
out vec2 st;
out vec3 normal;
out vec3 pos;
void main() {
 gl_Position=vec4(point.xy,-point.z*.22,1);
 st=uv;
 normal=norm;
 pos=point;
}"""

FRAG = """#version 330
uniform sampler2D diffuse;
uniform sampler2D specular;
uniform sampler2D emissive;
uniform sampler2D bump;
uniform sampler2D ao;
uniform vec4 uv_params[6];
uniform float rotations[6];
uniform vec4 tint[6];
uniform float bias_value[6];
uniform sampler2D mask;
uniform sampler2D scene;
uniform bool refract_layer;
uniform float distortion;
uniform bool use_mask;
uniform vec3 team;
uniform float opacity;
uniform float cutoff;
uniform bool use_team;
uniform bool use_normal;
uniform bool blend;
in vec2 st;
in vec3 normal;
in vec3 pos;
out vec4 outColor;
vec4 layer(sampler2D img,int i) {
 vec2 pt=st*uv_params[i].xy;
 float a=rotations[i];
 pt=mat2(cos(a),sin(a),-sin(a),cos(a))*(pt-.5)+.5+uv_params[i].zw;
 return texture(img,pt)*tint[i]+vec4(vec3(bias_value[i]),0.);
}
void main() {
 vec4 d=layer(diffuse,0);
 if(use_mask) d.a*=layer(mask,5).r;
 if(refract_layer) {
   vec2 uv=gl_FragCoord.xy/vec2(textureSize(scene,0));
   vec2 delta=layer(bump,1).ag*2.-1.;
   vec2 displaced=clamp(uv+delta*distortion*d.r,vec2(0.),vec2(1.));
   outColor=vec4(texture(scene,displaced).rgb,opacity);
   return;
 }
 if(d.a<cutoff) discard;
 vec3 base=d.rgb;
 if(use_team) base+=team*(1.-d.a)*.68;
 vec3 n=normalize(normal);
 if(n.z<0.) n=-n;
 if(use_normal) {
   vec3 dx=dFdx(pos), dy=dFdy(pos);
   vec2 ux=dFdx(st), uy=dFdy(st);
   vec3 tx=dx*uy.y-dy*ux.y;
   vec3 ty=dy*ux.x-dx*uy.x;
   float signUV=sign(ux.x*uy.y-ux.y*uy.x);
   if(length(tx)>1e-7 && length(ty)>1e-7) {
     vec2 b=layer(bump,1).ag*2.-1.;
     n=normalize(n+signUV*.52*(normalize(tx)*b.x-normalize(ty)*b.y));
   }
 }
 vec3 light=normalize(vec3(-.55,.85,.64));
 float key=max(dot(n,light),0.);
 float rim=pow(1.-max(0.,n.z),3.);
 float shine=pow(max(dot(n,normalize(light+vec3(0.,0.,1.))),0.),28.);
 vec3 s=layer(specular,2).rgb;
 vec3 glow=layer(emissive,3).rgb;
 float occlusion=.55+.45*layer(ao,4).r;
 vec3 color=base*(vec3(.57,.63,.74)+vec3(.86,.83,.74)*key)*occlusion;
 color+=shine*(s*.94+.06)+vec3(.13,.2,.3)*rim+glow*1.18;
 outColor=vec4(color,opacity*((blend||use_mask)?d.a:1.));
}"""

MAPS={'diffuse':(148,156,168,255),'normal':(128,128,255,128),'specular':(0,0,0,255),
      'emissive':(0,0,0,255),'ao':(255,255,255,255),'alpha':(255,255,255,255)}


def texture_provider(rows,locale=None):
    """Select a preview candidate within the active stack, preserving same-tier ambiguity."""
    for origin in ('project','dependency','official'):
        tier=[r for r in rows if r['origin']==origin and r['active']]
        if tier:
            if locale and len(tier)>1 and len({r['component'] for r in tier})==1:
                localized=[r for r in tier if r['locale']==locale.lower()]
                if localized:
                    tier=localized
            return tier[0] if len(tier)==1 else None
    return None


def texture_candidates(name):
    yield name
    if name.endswith('.dds.dds'):
        yield name[:-4]
    if name.startswith('assets/textures/') and name.count('assets/textures/')==2:
        tail=name.rsplit('assets/textures/',1)[1]
        if '/' not in tail and tail.endswith('.dds'):
            yield 'assets/textures/'+tail
    if '/' not in name and name not in ('.','..'):
        yield 'assets/textures/'+name


def decode_texture(row,reader):
    if not row['size'] or row['size']>64*1024**2:
        raise ValueError('Texture size limit or archive member')
    if row['origin']=='official':
        raw=reader.read(row['virtual_path'])
    else:
        raw=_safe(Path(row['component']),row['virtual_path']).read_bytes()
    if not raw or len(raw)!=row['size']:
        raise ValueError('Texture unavailable or size changed')
    with Image.open(BytesIO(raw),formats=['DDS','TGA','PNG','JPEG']) as image:
        if image.width*image.height>16777216:
            raise ValueError('Texture budget')
        image.thumbnail((1024,1024))
        rgba=image.convert('RGBA')
    return rgba,dict(status='readable',provider=row['component'],file=row['virtual_path'],
                     origin=row['origin'],resolved=row.get('logical_path'),
                     sha256=hashlib.sha256(raw).hexdigest())


def texture_inputs(batches,slots,lookup,install,info):
    found={}
    data={}
    with ExitStack() as stack:
        reader=None
        for _,_,slot in batches:
            for material,_ in flattened(slots,slot):
                for role,layer in material.get('layers',{}).items():
                    path=logical(layer.get('path') or '')
                    if not path or (role not in MAPS and role not in ('strength','emissive2')) or path in found:
                        continue
                    row=lookup(path)
                    if not row:
                        found[path]={'status':'missing_or_ambiguous'}
                        continue
                    try:
                        if len(data)>=96:
                            raise ValueError('Texture budget')
                        if row['origin']=='official' and reader is None:
                            reader=stack.enter_context(native_reader(install))
                        data[path],found[path]=decode_texture(row,reader)
                    except (OSError,ValueError,SC2Error,NotImplementedError) as exc:
                        found[path]=dict(status='unreadable',reason=str(exc))
        if reader and identity(install)!=info:
            raise SC2Error('graph_changed','Installation changed during model preview')
    return data,found


def frames(rig,slots,images,poses,team,size,*,direction=(.52,-.81,.34),fx=None,focus=False):
    import moderngl as gl
    with ExitStack() as stack:
        try:
            ctx=gl.create_standalone_context(require=330)
        except Exception as exc:
            # Native glcontext backends can raise a plain Exception on headless hosts.
            raise ValueError(f'OpenGL 3.3 context unavailable: {exc}') from exc
        stack.callback(ctx.release)
        # Resource finalizers from an earlier standalone context must never
        # delete a reused GL object name while another context is current.
        ctx.gc_mode='context_gc'
        stack.callback(ctx.gc)
        prog=ctx.program(vertex_shader=VERT,fragment_shader=FRAG)
        fb=ctx.simple_framebuffer((size*2,size*2),components=4)
        fb.use()
        ctx.enable(gl.DEPTH_TEST|gl.BLEND)
        ctx.blend_func=gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA
        ctx.depth_func='<='
        prog['team'].value=tuple(v/255 for v in bytes.fromhex(team))
        textures={}
        for key,image in images.items():
            tex=ctx.texture(image.size,4,image.tobytes())
            tex.build_mipmaps()
            textures[key]=tex
        for i,(role,color) in enumerate(MAPS.items()):
            textures[role]=ctx.texture((1,1),4,bytes(color))
            prog[{'normal':'bump','alpha':'mask'}.get(role,role)].value=i
        vbo=ctx.buffer(reserve=len(rig.vertices)*32)
        ebo=ctx.buffer(rig.faces.astype('u4').tobytes())
        vao=ctx.vertex_array(prog,[(vbo,'3f 3f 2f','point','norm','uv')],ebo)
        eye=np.array(direction,dtype=float)
        eye/=np.linalg.norm(eye)
        right=np.cross([0,0,1],eye)
        right/=np.linalg.norm(right)
        view=np.array([right,np.cross(eye,right),eye],dtype='f4').T
        visible=slice(None)
        if focus:
            visible=np.unique(np.concatenate([rig.faces[i:i+n] for i,n,_ in rig.batches]))
        lo=np.min([np.min(p[visible]@view,axis=0) for p in poses],axis=0)
        hi=np.max([np.max(p[visible]@view,axis=0) for p in poses],axis=0)
        scale=1.76/max(1e-7,max((hi-lo)[:2]))
        center=(lo+hi)*.5
        draws=[]
        for start,count,slot in rig.batches:
            for material,alpha in flattened(slots,slot):
                if material['family']=='MAT_':
                    draws.append((start,count,material,alpha))
        distortions=[]
        if draws:
            for start,count,slot in rig.batches:
                for material,alpha in flattened(slots,slot):
                    if material['family']=='DIS_':
                        layers=dict(material['layers'])
                        layers['diffuse']=layers.get('strength') or {}
                        distortions.append((start,count,dict(layers=layers,blend=0,cutout=0,
                                            distortion=material['strength']),alpha))
        if not draws:
            # A distortion-only mesh has no base colour. Display its actual
            # strength mask and normal map, without simulating the scene behind it.
            for start,count,slot in rig.batches:
                for material,alpha in flattened(slots,slot):
                    if material['family']=='DIS_':
                        layers=dict(material['layers'])
                        layers['diffuse']=layers.get('strength') or {}
                        draws.append((start,count,dict(layers=layers,blend=0,cutout=0),alpha))
        has_volume=any(slots[idx]['family']=='VOL_' for _,_,idx in rig.batches)
        if not draws and not has_volume:
            raise ValueError('No supported render batches')
        draws.sort(key=lambda d:d[2]['blend']!=0)
        prog['scene'].value=len(MAPS)
        if distortions:
            backdrop=ctx.texture(fb.size,4)
            backdrop_fb=ctx.framebuffer(color_attachments=[backdrop])
        else:
            textures['diffuse'].use(len(MAPS))
        default=((1.,1.,0.,0.),0.,(1.,1.,1.,1.),0.)
        for frame_index,points in enumerate(poses):
            xy=(points@view-center)*scale
            tri=xy[rig.faces]
            face=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
            normals=np.zeros_like(xy)
            for j in range(3):
                np.add.at(normals,rig.faces[:,j],face)
            normals/=np.maximum(np.linalg.norm(normals,axis=1)[:,None],1e-9)
            vbo.write(np.column_stack((xy,normals,rig.uv)).astype('f4').tobytes())
            fb.clear(.069,.09,.132,1.)
            for draw_index,(start,count,material,alpha) in enumerate(draws+distortions):
                if draw_index==len(draws):
                    ctx.copy_framebuffer(backdrop_fb,fb)
                    fb.use()
                    backdrop.use(len(MAPS))
                prog['refract_layer'].value='distortion' in material
                prog['distortion'].value=float(np.clip(material.get('distortion',0.)*.002,-.1,.1))
                keys={k:logical(v.get('path') or '') for k,v in material['layers'].items()}
                for i,role in enumerate(MAPS):
                    textures.get(keys.get(role),textures[role]).use(i)
                states=[]
                for role in MAPS:
                    section=material['layers'].get(role,{}).get('section')
                    curves=fx.layers.get(section) if fx else None
                    states.append(layer_state(curves,fx.times[frame_index]) if curves else default)
                for name,values in zip(('uv_params','rotations','tint','bias_value'),zip(*states)):
                    prog[name].write(np.asarray(values,dtype='f4').tobytes())
                prog['use_mask'].value=keys.get('alpha') in images and material['blend']!=0
                prog['opacity'].value=float(np.clip(alpha,0.,1.))
                prog['use_team'].value=material['layers'].get('diffuse',{}).get('channels')==1 and material['blend']==0
                prog['use_normal'].value=keys.get('normal') in images
                prog['cutoff'].value=material['cutout']/255
                prog['blend'].value=material['blend'] in (1,2)
                vao.render(mode=gl.TRIANGLES,vertices=count*3,first=start*3)
            # The orthographic fit leaves at least 6% clear on each side.
            # Reject stale or corrupt GPU readback before caching frames.
            pixels=fb.read(components=3,alignment=1)
            validate_border(pixels,fb.size)
            frame=Image.frombytes('RGB',fb.size,pixels)
            image=frame.transpose(Image.Transpose.FLIP_TOP_BOTTOM).resize((size,size),Image.Resampling.LANCZOS)
            if has_volume:
                sim.volume(image,rig,slots,points,view,center,scale,fx,frame_index)
            yield fx.overlay(image,frame_index,view,center,scale,images) if fx else image


def validate_border(pixels,size):
    width,height=size
    rgb=np.frombuffer(pixels,dtype=np.uint8).reshape(height,width,3)
    border=np.concatenate((rgb[0],rgb[-1],rgb[:,0],rgb[:,-1]))
    if np.any(np.abs(border.astype(np.int16)-[18,23,34])>2):
        raise ValueError('Invalid offscreen frame border')


def select_clip(clips,animation):
    matches=[c for c in clips if c['name'].casefold()==animation.casefold()]
    if not matches:
        matches=[c for c in clips if animation=='#'+str(c['index'])]
    if len(matches)!=1:
        raise SC2Error('ambiguous_animation' if matches else 'unknown_animation',
                       'Select one sequence by name or #index',
                       choices=[dict(name=c['name'],selector='#'+str(c['index'])) for c in matches or clips])
    return matches[0]


def validate_activation(mode,actor_state=None):
    if mode in (None,'authored','diagnostic'):
        return
    if (mode=='actor' and actor_state and actor_state.get('alive') and actor_state.get('class')
            in ('CActorBeamSimple','CActorBeamStandard','CActorSplat')):
        return
    if not isinstance(mode,list) or not 1<=len(mode)<=256:
        raise SC2Error('invalid_graph','Expected authored, diagnostic or timed effect_activation')
    prev=-1
    for event in mode:
        if (not isinstance(event,dict) or set(event)!={'ms','active'}
                or type(event['ms']) is not int or not prev<event['ms']<=600000
                or type(event['active']) is not bool):
            raise SC2Error('invalid_graph','Expected increasing activation times and boolean states')
        prev=event['ms']


def preview(directory,data,row,lookup,install,info,animation=None,fps=24,team='3d83ff',cancel=None,external_data=None,replacement=None,material_slot=None,actor_state=None,effect_activation=None):
    from imageio_ffmpeg import get_ffmpeg_exe
    validate_activation(effect_activation,actor_state)
    if effect_activation is not None and not animation:
        raise SC2Error('invalid_graph','Effect activation requires an animation')
    if len(team)!=6 or any(c not in '0123456789abcdefABCDEF' for c in team) or not 1<=fps<=60:
        raise SC2Error('invalid_graph','Expected six RGB hex digits and 1–60 fps')
    reader=Reader(data)
    systems=emitters(reader)
    parts=sim.scene_parts(reader)
    try:
        rig=Rig(data)
    except ValueError as exc:
        if str(exc)!='No static mesh' or not (systems or any(parts)) or external_data:
            raise
        rig=None
    if material_slot is not None:
        if not rig or not any(b[2]==material_slot for b in rig.batches):
            raise SC2Error('invalid_graph','Choose a drawn mesh material slot')
        rig.batches=[b for b in rig.batches if b[2]==material_slot]
        systems=[]
        parts=([],[])
    external=Reader(external_data) if external_data else None
    external_digest=hashlib.sha256(external_data).hexdigest() if external else None
    clips=(external or reader).clips()
    selected=select_clip(clips,animation) if animation else None
    digest=hashlib.sha256(data).hexdigest()
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        path=Path(tmp)/'input.m3'
        path.write_bytes(data)
        result=model_record(path)
        result.pop('path',None)
        if not result.get('material_table'):
            raise ValueError(result.get('reason','No material metadata'))
        slots=result['material_table']['slots']
        if replacement:
            from .graph_actor import replace_layers
            result['texture_replacements']=replace_layers(slots,replacement)
        batches=list(rig.batches) if rig else []
        import struct
        if selected or not rig:
            batches.extend((0,0,struct.unpack_from('<I',data,p+4)[0]) for p,_ in systems[:64])
            for group,offset in zip(parts,(4,8)):
                batches.extend((0,0,sim.u32(reader,p+offset)) for p,_ in group[:64])
        images,evidence=texture_inputs(batches,slots,lookup,install,info)
        if replacement and replacement['path'] not in images:
            raise SC2Error('actor_texture_unavailable',replacement['path'])
        diagnostic=rig is not None and not any(mat['family']=='MAT_' for _,_,slot in rig.batches for mat,_ in flattened(slots,slot))
        key=hashlib.sha256(json.dumps([digest,external_digest,evidence,selected,fps,team,replacement,material_slot,actor_state,effect_activation,'rig-v13'],sort_keys=True).encode()).hexdigest()
        dest=directory/(key+'.png')
        video=directory/(key+'.mp4')
        cache=directory/(key+'.json')
        if cache.exists() and dest.exists():
            cached=json.loads(cache.read_text('utf8'))
            if not cached.get('video_path') or video.exists():
                return dict(cached,cache_hit=True)
        tracks={}
        times=[0.]
        if selected:
            tracks=rig.external_tracks(external,selected) if external else reader.tracks(selected,effects=True)
            duration=selected['end']-selected['start']
            if duration<=0:
                raise ValueError('Empty sequence')
            count=min(360,max(2,round(fps*duration/1000)))
            if rig and count*len(rig.vertices)>24000000:
                raise ValueError('Animation exceeds vertex budget, reduce fps')
            times=[selected['start']+min(i*1000/fps,duration-1) for i in range(count)]
        fx=Effects(reader,slots,tracks,times,systems if not external else [],selected,parts if not external else None,rig is None,effect_activation) if selected else None
        if fx and not rig and not (fx.count or any(fx.parts)):
            raise SC2Error('no_particle_emission','No visible textured particles in the selected interval',
                           clip=selected,particle_systems=fx.systems,activation_source=fx.activation_source)
        if not rig and not fx:
            raise ValueError('Select a particle animation')
        poses=[]
        for time in times:
            _check_cancel(cancel)
            if rig:
                poses.append(rig.pose(tracks,time))
        displacement=max(float(np.linalg.norm(v-poses[0],axis=1).max()) for v in poses) if poses else 0.
        # A fixed expression may differ from bind pose while its endpoints
        # differ by only a few float32 rounding units.
        tolerance=1e-6*max(1.,float(np.ptp(rig.vertices,axis=0).max())) if rig else 0.
        if poses and displacement<=tolerance:
            poses=[poses[0]]*len(poses)
        moving=bool(selected and (displacement>tolerance or fx.count or fx.layers or any(fx.parts) or fx.density))
        if selected and not moving:
            poses=poses[:1]
            times=times[:1]
        target=Path(tmp)/'clip.mp4'
        size=640
        proc=None
        stream=None
        changed=False
        try:
            if moving:
                stream=target.open('wb')
                proc=subprocess.Popen([get_ffmpeg_exe(),'-hide_banner','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24',
                        '-s',f'{size}x{size}','-r',str(fps),'-i','pipe:0','-an','-c:v','libx264','-crf','16',
                        '-threads','3','-pix_fmt','yuv420p','-movflags','+frag_keyframe+empty_moov+default_base_moof',
                        '-f','mp4','pipe:1'],stdin=subprocess.PIPE,stdout=stream)
            stream_frames=(frames(rig,slots,images,poses,team,size,fx=fx,focus=material_slot is not None) if rig else fx.standalone(images,size))
            for i,image in enumerate(stream_frames):
                _check_cancel(cancel)
                _progress(cancel,76+22*i//len(times),f'M3 {i+1}/{len(times)}')
                if actor_state:
                    from .graph_events import composite
                    image=composite(image,actor_state)
                if i==0:
                    image.save(Path(tmp)/'still.png')
                if proc:
                    pixels=image.tobytes()
                    if i==0:
                        first_pixels=pixels
                    elif pixels!=first_pixels:
                        changed=True
                    proc.stdin.write(pixels)
            if proc:
                proc.stdin.close()
                if proc.wait(timeout=60):
                    raise ValueError('Video encoding failed')
                stream.close()
                if changed:
                    os.replace(target,video)
        finally:
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait()
            if stream:
                stream.close()
        os.replace(Path(tmp)/'still.png',dest)
        result.update(path=str(dest),video_path=str(video) if changed else None,clip=selected,
                      material_slot=material_slot,particle_systems=len(systems),particle_samples=fx.count if fx else 0,
                      ribbons=len(parts[0]),projectors=len(parts[1]),
                      volumes=sum(m['family']=='VOL_' for m in slots),
                      diagnostic_parts=fx.diagnostic_parts if fx else False,
                      activation_source=fx.activation_source if fx else None,
                      effect_activation=effect_activation,
                      collision_contacts=fx.collisions if fx else 0,
                      collision_boxes=len(fx.boxes) if fx else 0,
                      preceding_clip=fx.preroll if fx else None,
                      carried_particles=fx.carried if fx else 0,
                      first_emission_at_birth=fx.first_emission if fx else False,
                      particle_limit=fx.limited if fx else False,
                      animated_layers=len(fx.layers) if fx else 0,
                      shading='effect' if not rig and any(parts) else 'particle' if not rig else 'distortion_mask' if diagnostic else 'standard',
                      motion_status=('animated' if changed else 'no_visible_change' if moving
                                     else 'no_sampled_mesh_motion' if selected else 'bind_pose'),
                      sequence_list=clips,frame_count=len(times) if changed else 1,fps=fps,team_color=team,
                      external_animation_sha256=external_digest,track_count=len(tracks),
                      truncated=bool(selected and duration*fps>360000),max_vertex_motion=displacement,
                      texture_sources=evidence,vertices=len(rig.vertices) if rig else 0,triangles=len(rig.faces) if rig else 0,
                      view='skeletal_preview' if selected else 'material_preview',engine_rendered=False,
                      limitations=['Approximate standard shading and composite layers. Sampled billboard particles and layer animation. Mixed distortion uses screen-space refraction. Ribbon strips, ground decals, ground and static bounds collisions, and homogeneous box volumes are approximations.'])
        out=Path(tmp)/'manifest.json'
        out.write_text(json.dumps(result,allow_nan=False),'utf8')
        os.replace(out,cache)
        return dict(result,cache_hit=False)
