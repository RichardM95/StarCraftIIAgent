"""Resolve explicit preview events from the selected component's local catalogs."""
import xml.etree.ElementTree as ET
from pathlib import Path

from .assets import _safe
from .errors import SC2Error
from .graph_store import logical


def definition(root,family,object_id,dependencies=()):
    path=_safe(Path(root),f'Base.SC2Data/GameData/{family}Data.xml')
    if not path.is_file() or path.stat().st_size>64*1024**2:
        raise SC2Error('actor_catalog_unavailable',family)
    try:
        items=[x for x in ET.parse(path).getroot() if x.get('id')==object_id and x.tag.startswith('C'+family)]
    except ET.ParseError as exc:
        raise SC2Error('invalid_graph','Invalid actor preview catalog') from exc
    if not items and dependencies:
        for dep in dependencies:
            other=Path(dep)/f'Base.SC2Data/GameData/{family}Data.xml'
            if not other.is_file():
                continue
            path=_safe(Path(dep),f'Base.SC2Data/GameData/{family}Data.xml')
            if path.stat().st_size>64*1024**2:
                raise SC2Error('actor_catalog_unavailable',family)
            try:
                items.extend(x for x in ET.parse(path).getroot()
                             if x.get('id')==object_id and x.tag.startswith('C'+family))
            except ET.ParseError as exc:
                raise SC2Error('invalid_graph','Invalid dependency catalog') from exc
    if len(items)!=1:
        raise SC2Error('actor_definition_unavailable',f'Expected one explicit {family} definition for {object_id}')
    return items[0]


def value(node,name,default=None):
    field=node.find(name)
    return field.get('value',default) if field is not None else default


def actor_event(root,actor_id,event,dependencies=(),state=None):
    actor=definition(root,'Actor',actor_id) if not state else None
    base=value(actor,'Model',actor_id) if actor is not None else state.get('base_model',actor_id)
    choices=[]
    for node in actor.findall('On') if actor is not None else ():
        send=node.get('Send','').split()
        if send and send[0] in ('ModelSwap','TextureSelectById') and node.get('Terms'):
            choices.append(dict(terms=node.get('Terms'),send=node.get('Send')))
    chosen=[x for x in choices if x['terms']==event]
    if event is not None and len(chosen)!=1:
        raise SC2Error('unknown_actor_event','Use one exact local On Terms value',choices=choices)
    model_id=base
    texture_id=None
    if chosen:
        command,*args=chosen[0]['send'].split()
        if len(args)!=1:
            raise SC2Error('unsupported_actor_message',chosen[0]['send'])
        if command=='ModelSwap':
            model_id=args[0]
        else:
            texture_id=args[0]
    if state:
        model_id=state['model']
        texture_id=state['texture']
    model=definition(root,'Model',model_id,dependencies)
    target=value(model,'Model')
    if not target or not target.lower().endswith('.m3'):
        raise SC2Error('actor_model_unavailable',model_id)
    result=dict(actor=actor_id,base_model=base,model=model_id,target=logical(target),
                events=choices,event=chosen[0] if chosen else None,scope='local_explicit_event')
    if texture_id:
        tex=definition(root,'Texture',texture_id,dependencies)
        slot=value(tex,'Slot')
        file=value(tex,'File')
        prefixes=[d.get('Prefix') for d in model.findall('TextureDeclares') if d.get('Prefix')
                  and any(a.get('Slot')==slot for a in d.findall('Adaptions'))]
        if not slot or not file or not prefixes:
            raise SC2Error('actor_texture_unbound',texture_id)
        result['replace']=dict(id=texture_id,slot=slot,path=logical(file),prefixes=prefixes)
    return result


def replace_layers(slots,rule):
    matches=[]
    for index,slot in enumerate(slots):
        for role,layer in slot.get('layers',{}).items():
            name=logical(layer.get('path') or '')
            if role!=rule['slot'].split('.')[-1]:
                continue
            if any(name.split('/')[-1].startswith(prefix.casefold()) for prefix in rule['prefixes']):
                matches.append(dict(material=index,role=role,original=name,replacement=rule['path']))
                layer['path']=rule['path']
    if not matches:
        raise SC2Error('actor_texture_unbound','No matching model layer for the declared slot and prefix')
    return matches
