"""Actor sound payloads and their sources, separate from optional auditions."""
from collections import defaultdict
import re

from .graph_scope import invalid


SLOTS = {'LaunchSound':'LaunchAssets', 'ImpactSound':'ImpactMap', 'DamageSound':'DamageMap',
         'ContainerSound':'ContainerAssets', 'HarnessSound':'Map'}


def payloads(node):
    for field in node:
        actor=field.get('value')
        if field.tag in SLOTS and actor:
            for item in node.findall(SLOTS[field.tag]):
                nested=item.find('Sound')
                sound=nested.get('value') if nested is not None else item.get('Sound')
                if sound:
                    yield actor,sound.replace('##id##',node.get('id','')),field.tag,item.get('index','None')
        elif field.tag in ('DeathActorSound','DeathActorVoice') and actor:
            key='SoundLink' if field.tag.endswith('Sound') else 'VoiceLink'
            for item in node:
                if item.tag not in ('DeathArray','DeathCustoms'):
                    continue
                link=item.find(key)
                sound=link.get('value') if link is not None else item.get(key)
                if sound:
                    key_node=item.find('Name')
                    variant=item.get('Name') or (key_node.get('value') if key_node is not None else None)
                    yield actor,sound,field.tag,item.get('index') or variant or ('Normal' if item.tag=='DeathArray' else 'Custom')
        elif field.tag=='EventDataSound' and field.get('Actor'):
            yield field.get('Actor'),field.get('Sound'),field.tag,field.get('Name')
        elif field.tag=='On':
            parts=field.get('Send','').split()
            if len(parts)==3 and parts[0]=='Create':
                yield parts[1],parts[2],'Create',field.get('Terms')
        elif field.tag.endswith('TerrainSquibSound') and actor:
            yield actor,None,field.tag,None
        elif field.tag.startswith('PhysicsImpact') and field.get('ActorSound'):
            yield field.get('ActorSound'),field.get('Sound'),field.tag,field.get('index')


def candidates(world,actor):
    catalog=world.catalog
    if not hasattr(catalog,'sound_consumers'):
        result=defaultdict(list)
        for name,node in world.m.defs.items():
            for target,sound,slot,index in payloads(node):
                if target in world.m.defs and world.m.defs[target].tag=='CActorSound':
                    result[target].append(dict(owner=name,slot=slot,index=index,sound=sound))
        catalog.sound_consumers=result
    return catalog.sound_consumers.get(actor,[])


def explain(world,uid,sound):
    a=world.m.actors[uid]
    name=a['id']
    if a.get('payload'):
        return dict(reason='owner_sound_missing',owner=a['payload'],owner_count=1,
                    contexts=[],readable_candidates=0)
    records=candidates(world,name)
    available=[x for x in records if x['sound'] and world.catalog.assets(x['sound'])]
    reason=('empty_sound' if not sound else 'runtime_payload' if any(
            x['slot']!='Create' or x['sound'] for x in records) else
            'explicit_id_missing' if 'sound' in a else 'implicit_id_missing')
    return dict(reason=reason,owner_count=len(set(x['owner'] for x in records)),
                contexts=(available or records)[:12],readable_candidates=len(available))


def audition(world,uid,sound,evidence):
    # These are listening examples only. Never overwrite or report a catalog match.
    if evidence['readable_candidates']:
        match=evidence['contexts'][0]
        return match['sound'],match
    name=world.m.actors[uid]['id']
    if name!=sound or evidence['reason']=='owner_sound_missing':
        return None,None
    stem=re.sub(r'^(KRB[^_]+_)|(?:GAG|G2|G|W)$','',sound)
    if stem!=name and world.catalog.assets(stem):
        return stem,dict(match='variant_name')
    words=re.findall(r'[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+',stem)
    if len(words)>=4:
        suffix=''.join(words[1:])
        matches=[n for n in world.catalog.sounds if n.endswith(suffix) and world.catalog.assets(n)]
        if len(matches)==1:
            return matches[0],dict(match='unique_suffix')
    return None,None


def impact_sound(world,uid,contact):
    """Resolve an observed collision using TerrainMgr classification bounds."""
    m=world.m
    if not isinstance(contact,dict) or set(contact)!={'surface','side','material','relation','impulse'}:
        invalid('Expected surface, side, material, relation and impulse')
    impulse=contact['impulse']
    if (type(impulse) not in (int,float) or not 0<=impulse<1e12 or
            any(not isinstance(v,str) or not v or len(v.split())!=1 for k,v in contact.items() if k!='impulse')):
        invalid('Invalid physics contact')
    manager=m.defs.get('TerrainMgr')
    choices=set()
    if manager is not None:
        for rule in manager.findall('On'):
            terms=rule.get('Terms','').split()
            action=rule.get('Send','').split()
            if (rule.get('removed')=='1' or len(terms)!=9 or terms[:2]!=['PhysicsImpact;','PhysicsImpactClassify']
                    or terms[2:6]!=[contact[k] for k in ('surface','side','material','relation')]
                    or terms[6]!='Impulse' or len(action)!=2 or action[0]!='PhysicsImpactCustomize'):
                continue
            try:
                if float(terms[7])<=impulse<=float(terms[8]):
                    choices.add(action[1])
            except ValueError:
                continue
    if len(choices)!=1:
        m.defer(uid,'impact_classification',dict(contact=contact,choices=sorted(choices)))
        return
    name=choices.pop()
    links={item.get('SoundLink') for item in manager.findall('PhysicsImpacts')
           if item.get('Name')==name and item.get('SoundLink') and item.get('removed')!='1'}
    if len(links)!=1:
        m.defer(uid,'impact_sound_missing',name)
        return
    sound=links.pop()
    world.inference.log.append(dict(reason='physics sound',actor=uid,classification=name,
                                    contact=contact,sound=sound,source='TerrainMgr'))
    activate(world,uid,'PhysicsImpactDefault','None',sound,required=True,origin='TerrainMgr')


def activate(world,uid,slot,index,link=None,required=False,origin=None):
    m=world.m
    node=m.defs[m.actors[uid]['id']]
    entries=[(actor,sound) for actor,sound,field,variant in payloads(node)
             if field==slot and (variant==index or (variant is None and index=='None'))]
    if not entries and world.options.get('replay_chain') and required:
        m.defer(uid,'invalid_sound_payload',dict(slot=slot,index=index))
        return
    if link:
        if not world.catalog.assets(link) or not any(not sound or sound==link for _,sound in entries):
            m.defer(uid,'invalid_sound_payload',dict(slot=slot,index=index,link=link))
            return
        options={(actor,link) for actor,sound in entries if not sound or sound==link}
    else:
        options={(actor,sound) for actor,sound in entries if sound}
        if not options and entries:
            detail=dict(slot=slot,index=index)
            if world.options.get('auto_context'):
                detail.update(owner=node.get('id'),actors=sorted({a for a,_ in entries}),
                              reason='no_terrain_sound_link' if slot.endswith('TerrainSquibSound')
                                     else 'missing_runtime_link')
            if world.options.get('observed_only') and slot.endswith('TerrainSquibSound'):
                # A slot names a CActorSound. Its explicit Sound is a CSound
                # request even when a same-named Actor also exists.
                from .graph_events import inherited
                for actor in detail['actors']:
                    if actor not in m.defs or m.defs[actor].tag!='CActorSound':
                        continue
                    fields=[v for parent in inherited(m.defs,actor) for v in parent.findall('Sound')]
                    if not fields or fields[-1].get('removed')=='1':
                        continue
                    requested=fields[-1].get('value','').replace('##id##',actor)
                    if not requested or '##' in requested:
                        continue
                    status=('indexed' if world.catalog.assets(requested) else
                            'no_assets' if requested in world.catalog.sounds else 'missing_definition')
                    detail.setdefault('declared',[]).append(dict(actor=actor,sound=requested,status=status))
                    if status=='indexed':
                        options.add((actor,requested))
                    elif len(world.dependencies)<512:
                        world.dependencies[('Sound',requested,actor,slot,index)]=dict(
                            kind='Sound',id=requested,status=status,definition=actor,actor=uid,
                            owner=dict(owner=node.get('id'),slot=slot,index=index,origin='actor_field'),
                            ms=m.clock)
                if options:
                    origin='actor_field'
            if not options:
                m.defer(uid,'missing_sound_payload',detail)
                return
    if len(options)>1:
        m.defer(uid,'ambiguous_sound_payload',dict(slot=slot,index=index))
    elif options:
        actor,sound=options.pop()
        if actor not in m.defs or m.defs[actor].tag!='CActorSound':
            m.defer(uid,'missing_sound_actor',actor)
            return
        child=m.spawn(actor,uid)
        m.actors[child].update(sound=sound,payload=dict(owner=node.get('id'),slot=slot,index=index,origin=origin or ('event' if link else 'catalog')))
        m.post(child,'ActorCreation',props={'_sender':uid})


def validate(options,catalog):
    bindings=options.get('sound_bindings',{})
    if not isinstance(bindings,dict) or len(bindings)>128 or any(
            not isinstance(v,str) or not catalog.assets(v) for v in bindings.values()):
        invalid('Expected sound_bindings mapping Actor IDs to indexed sound IDs')
    if type(options.get('audition',False)) is not bool:
        invalid('Expected boolean audition')
