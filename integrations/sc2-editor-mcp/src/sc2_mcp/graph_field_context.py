"""Additional evidence for replaying events starting mid-scene."""
import math


def note(world, uid, field, value, source):
    log = world.inference.log
    if len(log) < 256:
        log.append(dict(reason='event context', actor=uid, ms=world.m.clock,
                        field=field, value=value, evidence=source))


def prepare(world, uid, event, props):
    m = world.m
    actor = m.actors[uid]
    kind, _, tail = event.partition('.')
    preview = world.options.get('preview_defaults')
    subject = props.get('subject', actor.get('subject'))
    def supply(key, value, source):
        if key not in props and not any(t.partition(' ')[0] == key for t in (*props.get('facts',{}), *m.facts)):
            props[key] = value
            note(world, uid, key, value, source)

    if (preview and uid==m.root and kind=='AbilMorph' and tail.endswith('.Start')
            and actor.get('unit') and not world.inference.existing('_BuildingTerrainFlatten')
            and '_BuildingTerrainFlatten' not in m.links and any(
                t.get('Target')=='_BuildingTerrainFlatten' and t.get('Terms','').startswith('AbilMorph.')
                for t in m.rules[uid])):
        normal='UnitBirth.'+actor['unit']+'.Normal'
        names=[t.get('Send','').split()[1] for t in m.rules[uid] if t.get('Terms')==normal
               and t.get('Send','').startswith('Create ') and len(t.get('Send').split())==2
               and t.get('Send').split()[1] in world.inference.index()[1]['_BuildingTerrainFlatten']]
        if len(names)==1 and not any(v['id']==names[0] for v in m.actors.values()):
            dst=world.inference.peer(names[0],normal,start=True)
            if dst:
                m.actors[dst]['parent']=uid
                note(world,uid,'_BuildingTerrainFlatten',names[0],'preview_normal_birth')
    if kind=='AbilMorph' and tail.endswith('.Finish') and actor.get('morph'):
        for key,val in actor['morph'].items():
            supply(key,val,'morph_start')
    if kind == 'WeaponStart':
        target = props.get('subject') or actor.get('weapon_target') or m.roles.get('Target') or subject
        other = m.actors.get(target, {})
        if other.get('alive') and 'position' in other and 'position' in actor:
            dx,dy,dz = (b-a for a,b in zip(actor['position'],other['position']))
            distance = math.hypot(dx,dy)
            supply('WeaponTargetDistance', distance, 'live_positions')
            supply('WeaponTargetElevation', str(math.degrees(math.atan2(dz,distance))), 'live_positions')
        elif preview and target is None:
            supply('WeaponTargetDistance', 0., 'preview_coincident')
            supply('WeaponTargetElevation', '0', 'preview_coincident')
    if kind == 'Effect' and 'At' not in props:
        roles = [k for k in ('Caster','Target') if m.roles.get(k)==subject and subject is not None]
        if len(roles)==1:
            supply('At',roles[0],'live_role')
        elif m.roles.get('Caster')==uid or m.roles.get('Target')==uid or m.roles.get('Effect')==uid:
            roles=[k for k in ('Caster','Target','Effect') if m.roles.get(k)==uid]
            if len(roles)==1:
                supply('At',roles[0],'receiver_role')
        elif preview and subject is None and (actor['class']=='CActorAction' or any(
                r.get('Terms','').split(';')[0].strip()==event and 'At Effect' in r.get('Terms','')
                and r.get('Send')=='Create' for r in m.rules[uid])):
            supply('At','Effect','preview_action')
    if kind != 'AbilMorph':
        return
    links = world.inference.sources()
    ability = tail.partition('.')[0]
    old = props.get('MorphFrom') or actor.get('unit')
    new = props.get('MorphTo')
    candidates = links.morphs.get(old, set())
    if ability not in ('','*'):
        candidates = {(ability, unit) for unit in links.destinations.get(ability,())}
    found = [(a,u) for a,u in candidates if not new or u==new]
    if len(found)==1:
        ability, dest = found[0]
        supply('MorphTo',dest,'ability_target')
    if ability not in ('','*'):
        actor_key,path=links.actor_key(ability)
        if actor_key:
            supply('AbilKey',actor_key,'ActorKey: '+' > '.join(path))
        keys = [k for k in ('RootUp','RootDown','BurrowUp','BurrowDown') if ability.endswith(k)]
        if preview and keys:
            supply('AbilKey',keys[0],'ability_suffix')
        elif preview:
            supply('AbilKey',ability,'preview_ability_id')
    if preview and not new and old and 'MorphTo' not in props:
        if old.endswith('Burrowed') and old[:-8] in world.catalog.units:
            supply('MorphTo',old[:-8],'preview_unit_pair')


def sample_unit(world, uid, key):
    """A deterministic scene witness, never considered a live participant."""
    m = world.m
    inf = world.inference
    if (not world.options.get('preview_defaults') or uid!=m.root or m.roles.get('Target')
            or world.options.get('participants') or world.options.get('unit')
            or any(v['class']=='CActorUnit' and v['alive'] for v in m.actors.values())):
        return None
    catalog = world.catalog
    if not hasattr(catalog,'sample_units'):
        catalog.sample_units = {}
    if key not in catalog.sample_units:
        names = inf.index()[1][key] if key!='::Host' else inf.index()[1]['_Unit']
        catalog.sample_units[key] = sorted(n for n in names if
            m.defs[n].tag=='CActorUnit' and m.defs[n].get('unitName') in catalog.units
            and n not in catalog.references and m.defs[n].get('default')!='1')
    names = catalog.sample_units[key]
    if names:
        dst = inf.peer(names[0],'preview unit example','Target')
        if dst:
            m.actors[dst]['preview_sample']=True
            note(world,uid,key,names[0],'preview_sample')
            if len(inf.log)<256:
                inf.log.append(dict(reason='unit alternatives',actor=uid,count=len(names),examples=names[:5]))
            return dst


def restore(world, uid, target, event, command, props):
    m = world.m
    inf = world.inference
    if uid!=m.root or target in m.links or target in m.ref_store(uid,target) or inf.existing(target):
        return
    if target in ('_Unit','_Selectable','::Host'):
        if target=='::Host' and event!='ActorCopy':
            return
        dst = sample_unit(world,uid,target)
        if dst and target=='::Host':
            m.actors[uid]['parent']=dst
    elif target in m.defs and world.options.get('preview_defaults'):
        if any(v['id']==target for v in m.actors.values()):
            return
        triggers = [r.get('Terms','') for r in m.rules[uid] if r.get('Send')=='Create '+target
                    and not r.get('Target') and r.get('Terms','').startswith(('UnitBirth.','Effect.'))
                    and all(props.get('facts',{}).get(t.strip(),m.facts.get(t.strip(),
                            t.strip() in ('PlayerHasClanDecal','PlayerHasTrophy') and command=='Signal DestroyFlag'))
                            for t in r.get('Terms','').split(';')[1:])]
        if len(triggers)==1:
            dst=inf.peer(target,'prior creation '+triggers[0],start=True)
            if dst:
                m.actors[dst]['parent']=uid
                note(world,uid,target,triggers[0],'preview_predecessor')
                if ';' in triggers[0]:
                    note(world,uid,triggers[0].partition(';')[2].strip(),True,'preview_birth_condition')
    elif target.startswith('::global.') and world.options.get('preview_defaults'):
        writers = sorted(inf.index()[0][target])
        if not writers and command.startswith('Signal '):
            # A matching Signal listener does not register the requested global.
            # Only an explicitly requested placeholder may stand in for a writer.
            if not world.options.get('allow_placeholders'):
                return
            candidates=signal_peers(world,command,False)
            live=[i for i,v in m.actors.items() if v['alive'] and v['id'] in candidates]
            if len(live)==1:
                m.globals[target]=live[0]
                note(world,uid,target,live[0],'live_signal_receiver')
            elif not live and candidates and not world.options.get('participants'):
                flying='Flying' in world.options.get('unit_flags',[])
                preferred=[n for n in candidates if n.endswith('AirUnit' if flying else 'GroundUnit')]
                selected=preferred or sorted(candidates)
                dst=inf.peer(selected[0],'signal recipient')
                if dst:
                    m.actors[dst]['preview_sample']=True
                    m.globals[target]=dst
                    note(world,uid,target,selected[0],'preview_signal_receiver')
            return
        if len(writers)>1 and not any(v['id'] in writers for v in m.actors.values()):
            unit = m.actors.get(m.actors[uid].get('subject'),{}).get('unit')
            known = [n for n in writers if m.defs[n].get('unitName')==unit] if unit else []
            if len(known)==1 or (unit is None and not world.options.get('participants')):
                name=known[0] if known else writers[0]
                dst=inf.peer(name,'global registration',start=True)
                if dst:
                    note(world,uid,target,name,'subject_unit' if known else 'preview_sample')


def sender(world, uid, event):
    if not event.startswith('Signal.') or uid!=world.m.root:
        return
    m=world.m
    command='Signal '+event.split('.')[-1]
    names=signal_peers(world,command,True)
    live=[i for i,v in m.actors.items() if v['alive'] and v['id'] in names]
    if len(live)==1:
        return live[0]
    if not live and len(names)==1 and world.options.get('preview_defaults'):
        name=next(iter(names))
        note(world,uid,'sender',name,'preview_signal_writer')
        return world.inference.peer(name,'signal origin '+command)


def signal_peers(world, command, sending):
    m=world.m
    if not hasattr(world.catalog,'signal_writers'):
        readers={}
        writers={}
        for name,node in m.defs.items():
            for on in node.findall('On'):
                if on.get('removed')=='1':
                    continue
                event=on.get('Terms','').split(';')[0].strip()
                if event.startswith('Signal.'):
                    readers.setdefault('Signal '+event.split('.')[-1],set()).add(name)
                send=on.get('Send','')
                if send.startswith('Signal ') and on.get('Target') and on.get('removed')!='1':
                    writers.setdefault(send,set()).add(name)
        world.catalog.signal_writers=writers
        world.catalog.signal_readers=readers
    table=world.catalog.signal_writers if sending else world.catalog.signal_readers
    names=table.get(command,set())
    sources={r.get('_source') for r in m.defs[m.actors[m.root]['id']].findall('On')}
    local={name for name in names if any(r.get('_source') in sources for r in m.defs[name].findall('On'))}
    return local or names
