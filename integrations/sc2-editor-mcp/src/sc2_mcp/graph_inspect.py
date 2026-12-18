"""Bounded, evidence-labelled SC2 graph lookups and local image inspection."""
import hashlib
from io import BytesIO
import os
from pathlib import Path
import uuid

from .assets import _safe
from .errors import SC2Error
from .graph_store import native_reader, identity, logical

# Search aliases only. They never establish provider identity or dependency membership.
TERMS = {'凯瑞甘':'kerrigan','凯瑞根':'kerrigan','吉姆·雷诺':'raynor','雷诺':'raynor',
         '陆战队员':'marine','跳虫':'zergling','刺蛇':'hydralisk','狂热者':'zealot',
         '虫族':'zerg','异虫':'zerg','星灵':'protoss','神族':'protoss','人族':'terran'}


def gui_edges(root, cancel, relative='Triggers', local='local'):
    from xml.etree import ElementTree as ET
    from .casc import _check_cancel
    path = root/relative
    if not path.is_file():
        return
    doc = ET.parse(_safe(root,relative)).getroot()
    for lib in [doc,*doc.findall('Library')]:
        owner = lib.get('Id',local)
        for node in lib.findall('Element'):
            _check_cancel(cancel)
            if not node.get('Type') or not node.get('Id'):
                continue
            source = f"gui:{owner}:{node.get('Type')}:{node.get('Id')}"
            disabled = node.find('Disabled') is not None
            game = node.find('ValueGameType')
            value = node.findtext('Value')
            if game is not None and game.get('Type') and value and node.find("ValueType[@Type='gamelink']") is not None:
                yield source, f"object:{game.get('Type')}:{value}", 'ValueGameType', disabled
            if value and value.lower().endswith(('.dds','.m3','.ogg','.wav','.ogv','.tga')):
                yield source,'asset:'+logical(value),'literal_asset_candidate',disabled
            for ref in node:
                if ref.get('Type') and ref.get('Id') and ref.tag in {
                        'Action','Condition','Event','Parameter','FunctionDef','FunctionCall',
                        'Variable','ValueElement','SubFunction','Initializer','ReturnValue'}:
                    yield source, f"gui:{ref.get('Library',owner)}:{ref.get('Type')}:{ref.get('Id')}", ref.tag, disabled


def read_asset(root,install,info,row,reader=None):
    if not row['size'] or row['size']>128*1024**2:
        raise SC2Error('unsupported_preview','Expected a sized file of at most 128 MiB')
    path = row['virtual_path']
    if row['origin']=='official':
        if reader is None:
            with native_reader(install) as single:
                data = single.read(path)
        else:
            data = reader.read(path)
        if reader is None and identity(install)!=info:
            raise SC2Error('graph_changed','Installation changed')
    elif (row['origin']=='project' and Path(row['component'])==root or
          row['origin']=='dependency' and Path(row['component']).is_dir()):
        with _safe(Path(row['component']),path).open('rb') as stream:
            data = stream.read(128*1024**2+1)
    else:
        raise SC2Error('unsupported_preview','Only project and official textures are supported')
    if not data or len(data)!=row['size']:
        raise SC2Error('graph_changed','Asset missing or changed')
    return data


def image_preview(state, root, install, info, row, reader=None, *, lookup=None,
                  animation=None, fps=24, team_color='3d83ff', cancel=None,animation_source=None,replacement=None,material_slot=None,actor_state=None,effect_activation=None):
    from PIL import Image
    data=read_asset(root,install,info,row,reader)
    digest = hashlib.sha256(data).hexdigest()
    directory = state/'previews'/'sc2graph'
    directory.mkdir(exist_ok=True,parents=True)
    if (animation or animation_source) and row['extension']!='m3':
        raise SC2Error('invalid_graph','Animation requires an M3 model')
    fallback=None
    if row.get('extension')=='m3' and lookup:
        from .graph_render import preview
        import struct
        try:
            external=lookup(logical(animation_source)) if animation_source else None
            if animation_source and (not external or external['extension']!='m3a'):
                raise SC2Error('invalid_graph','Select one active M3A provider')
            motion=read_asset(root,install,info,external) if external else None
            result=preview(directory,data,row,lookup,install,info,animation,fps,team_color,cancel,motion,replacement,material_slot,actor_state,effect_activation)
            result['animation_source']=external
            return dict(result,source=row,sha256=digest,readability='readable')
        except (ValueError,IndexError,struct.error,ImportError) as exc:
            if animation or replacement or material_slot is not None:
                raise SC2Error('unsupported_animation',str(exc)) from exc
            fallback=str(exc)
    if row['kind']!='texture':
        from .graph_media import media
        result=media(directory,data,row,digest+'-'+row['extension']+'-v2')
        if fallback:
            result['material_preview_issue']=fallback
        return dict(result,source=row,sha256=digest,readability='readable',engine_rendered=False)
    dest = directory/(digest+'-v1.png')
    with Image.open(BytesIO(data),formats=['PNG','TGA','DDS','JPEG']) as image:
        width,height = image.size
        if width*height>16777216:
            raise SC2Error('unsupported_preview','Texture exceeds pixel budget')
        image.thumbnail((512,512))
        thumb = image.convert('RGBA')
        if not dest.exists():
            tmp = directory/(uuid.uuid4().hex+'.tmp')
            try:
                thumb.save(tmp,format='PNG')
                os.replace(tmp,dest)
            finally:
                tmp.unlink(missing_ok=True)
        from .graph_features import features
        return dict(path=str(dest),source=row,sha256=digest,width=width,height=height,
                    **features(thumb),mean_rgba=thumb.resize((1,1)).getpixel((0,0)),
                    readability='readable',engine_rendered=False)


def symbols(root, query, trace, limit, offset):
    from .script import inspect_script
    report = inspect_script(root,query)
    groups = ('call_graph',) if trace else ('functions','declarations','prototypes')
    rows = [dict(entry,group=group) for group in groups for entry in report[group]]
    return dict(items=rows[offset:offset+limit],total=len(rows),truncated=len(rows)>offset+limit,
                coverage='project_script_inspector',binding_verified=False,
                editable_source_verified=False,diagnostics=report['diagnostics'][:5])


def snapshot_paths(query, kind):
    from .official_assets import search, explain
    catalog = {'model':'Model','audio':'Sound','texture':'Button'}.get(kind)
    matches = search(query,catalog=catalog,limit=40)
    hits = {}
    for item in matches['items']:
        if item['template']:
            continue
        result = explain(item['catalog'],item['id'],item['component'])
        for row in result['paths']:
            if not row['unresolved_token']:
                hits[logical(row['reference'])]=item['id']
    return hits, matches['count']>40
