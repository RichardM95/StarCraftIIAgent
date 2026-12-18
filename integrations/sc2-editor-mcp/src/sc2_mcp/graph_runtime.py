"""Event-local evidence for offline Actor chain replay."""
from .graph_world import value


def update(world, actor, event, props):
    parts = event.split('.')
    if len(parts) >= 3 and parts[0] == 'Behavior' and parts[1] not in ('', '*'):
        counts = actor.setdefault('behaviors', {})
        if parts[-1] in ('On', 'Off'):
            counts[parts[1]] = int(parts[-1] == 'On')
    if parts[0] == 'UnitDeath':
        actor['death_effect'] = props.get('KilledByEffect')
    if parts[0] == 'UnitDeathCustomize' and actor.get('death_effect'):
        props.setdefault('KilledByEffect', actor['death_effect'])
    if parts[0] == 'AbilMorph':
        if parts[-1] == 'Start':
            actor['morph'] = {k:props[k] for k in ('MorphTo','MorphFrom','AbilKey') if k in props}
        elif parts[-1] in ('Finish','Cancel'):
            for key, val in actor.pop('morph', {}).items():
                props.setdefault(key, val)
        if 'MorphFrom' not in props and actor.get('unit'):
            props['MorphFrom'] = actor['unit']
        if parts[-1] == 'Finish' and props.get('MorphTo') in world.catalog.units:
            actor['unit'] = props['MorphTo']
    if 'subject' in props:
        actor['subject'] = props['subject']


def validator(world, node, actor):
    if node.tag == 'CValidatorUnitCompareBehaviorCount':
        name = value(node, 'Behavior')
        amount = value(node, 'Value', '0')
        if name and amount.isdigit():
            count = actor.get('behaviors', {}).get(name, 0)
            n = int(amount)
            return {'Eq':count == n, 'NE':count != n, 'GT':count > n, 'GE':count >= n,
                    'LT':count < n, 'LE':count <= n}.get(value(node, 'Compare', 'Eq'))
    if node.tag == 'CValidatorUnitCompareField' and value(node, 'Field') == 'Race':
        name = actor.get('unit')
        for _ in range(32):
            unit = world.catalog.units.get(name)
            if unit is None:
                break
            race = value(unit, 'Race')
            if race:
                return race == value(node, 'Value')
            name = unit.get('parent')
            if not name and getattr(world.catalog, 'default_race', None):
                return world.catalog.default_race == value(node, 'Value')


def preview(world, uid, term):
    # Unknown validators and missing event identities remain unresolved.
    key, _, arg = term.partition(' ')
    if key == 'FlyerHelper' and arg in ('None','Selected','All'):
        result = arg == 'None'
    elif key == 'Option' and arg.split()[:1] in (['Shader'], ['Shadow']):
        result = arg.endswith(' High')
    elif key == 'CreepEngulfs' and world.options.get('creep') is False:
        result = False
    elif key in ('PlayerHasClanDecal','PlayerHasTrophy','CanApplyActionPhysics','FromEffectTreeDescendant','KilledByEffect'):
        result = False
    else:
        return None
    log = world.inference.log
    if len(log) < 128:
        log.append(dict(reason='preview predicate', actor=uid, term=term, value=result))
    return result
