"""Consume time-ordered scene observations without manufacturing missing instances."""
from .graph_scope import invalid


def apply_observation(world, uid, event, props):
    m=world.m
    data=props.get('observation',{})
    if not isinstance(data,dict) or set(data)-{'positions','targets','hosts','fields','flyer_helper','globals','effect_sites'}:
        invalid('Unknown scene observation')
    def instance(label):
        if not isinstance(label,str) or label not in m.labels:
            invalid('Unknown observed instance')
        return m.labels[label]
    def entries(field):
        items=data.get(field,{})
        if not isinstance(items,dict) or len(items)>128:
            invalid('Expected a bounded observation map')
        return items.items()
    for label,position in entries('positions'):
        if not isinstance(position,list) or len(position)!=3 or any(
                type(n) not in (float,int) or not abs(n)<1e6 for n in position):
            invalid('Expected observed XYZ coordinates')
        m.actors[instance(label)]['position']=position[:]
    for field,attribute in [('targets','weapon_target'),('hosts','observed_host')]:
        for label,other in entries(field):
            actor=m.actors[instance(label)]
            if other is None:
                actor.pop(attribute,None)
            else:
                actor[attribute]=instance(other)
    for label,values in entries('fields'):
        if not isinstance(values,dict) or len(values)>128 or any(
                type(v) not in (float,int) or not abs(v)<1e12 for v in values.values()):
            invalid('Expected observed numeric fields')
        m.actors[instance(label)].setdefault('observed_fields',{}).update(values)
    for key,label in entries('globals'):
        if not isinstance(key,str) or not key.startswith('::global.'):
            invalid('Expected a global Actor reference')
        if label is None:
            m.globals.pop(key,None)
        else:
            m.globals[key]=instance(label)
    if 'flyer_helper' in data:
        value=data['flyer_helper']
        if value not in ('None','Selected','All'):
            invalid('Expected a flyer helper display setting')
        world.flyer_helper=value
    if hasattr(world,'flyer_helper'):
        for name in ('None','Selected','All'):
            props.setdefault('FlyerHelper',{}).setdefault(name,world.flyer_helper==name)
    for label,site in entries('effect_sites'):
        if site not in ('Caster','Target','Effect','Source','Launch','Impact'):
            invalid('Unknown effect site')
        if instance(label)==uid and event.startswith('Effect.'):
            props.setdefault('At',site)
    actor=m.actors[uid]
    if event=='ActorCreation':
        actor.pop('subject',None)
    subject=props.get('subject',actor.get('subject'))
    other=m.actors.get(subject)
    if other and other['alive'] and other['class']=='CActorUnit' and actor['class']!='CActorUnit':
        source=other
    else:
        source=actor
    name=props.get('MorphTo') if event.endswith('.Finish') and event.startswith('AbilMorph.') else source.get('unit')
    fields=world.catalog.unit(name) if name in world.catalog.units else {}
    props['unit_fields']={**fields,**source.get('observed_fields',{}),**props.get('unit_fields',{})}
    if data:
        world.inference.log.append(dict(reason='observation',ms=m.clock,actor=uid,fields=sorted(data)))


def receiver(m,uid,key):
    """Return (handled, destination); a dead subject cannot be replaced by an unrelated unit."""
    if key in m.links or key in m.ref_store(uid,key):
        return False,None
    actor=m.actors[uid]
    if key in ('::Host','_Host'):
        label=actor.get('observed_host')
    elif key in ('_Unit','_Selectable') and actor['class']!='CActorUnit':
        label=actor.get('subject',m.roles.get('Target'))
    else:
        return False,None
    if label is None:
        return False,None
    v=m.actors[label]
    if key in ('_Unit','_Selectable') and key not in v['aliases']:
        return True,None
    return True,label if v['alive'] else None


def dependencies(world, uid, rule, tests, command):
    """Record exact missing and reference-only dependencies for the matching event."""
    from .graph_actor_catalog import key
    m=world.m
    catalog=world.catalog
    def record(kind,name,status):
        item=(kind,name,status,key(rule))
        if len(world.dependencies)<512 and item not in world.dependencies:
            world.dependencies[item]=dict(kind=kind,id=name,status=status,rule=key(rule),actor=uid,ms=m.clock)
    for term in tests:
        test,_,name=term.lstrip('!').partition(' ')
        if test in ('ValidateUnit','ValidatePlayer') and name:
            if name not in catalog.conditions and name not in m.validators:
                record('Validator',name,'missing')
            elif ('validator',name) in getattr(catalog,'reference_checks',()):
                record('Validator',name,'starcoop_reference')
    parts=command.split()
    if len(parts)>1 and parts[0]=='Create':
        name=parts[1].replace('##unitName##',m.actors[uid].get('unit',''))
        if name not in m.defs:
            record('Actor',name,'missing')
        elif m.defs[name] is catalog.references.get(name):
            record('Actor',name,'starcoop_reference')
