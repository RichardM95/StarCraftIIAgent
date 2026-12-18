"""Reverse catalog paths for scoped preview actors. Do not infer a victim from its attacker."""
from collections import defaultdict, deque


class SceneLinks:
    def __init__(self, catalog, definitions):
        from .graph_world import read_layer
        self.units = defaultdict(set)
        self.effects = defaultdict(set)
        self.owners = defaultdict(set)
        self.caster_buffs = set()
        self.beams = defaultdict(set)
        self.deaths = defaultdict(set)
        self.proxy = defaultdict(set)
        self.morphs = defaultdict(set)
        self.ability_parents = {}
        self.actor_keys = {}
        self.ability_classes = {}
        self.default_keys = {}
        self.destinations = defaultdict(set)
        for name, node in definitions.items():
            if node.tag == 'CActorUnit':
                unit = node.get('unitName')
                if unit and unit in catalog.units:
                    self.units[unit].add(name)
                for child in node:
                    if child.tag in ('DeathActorModel', 'DeathActorModelLow', 'DeathCustoms'):
                        ref = child.get('value')
                        if child.tag == 'DeathCustoms':
                            nested = child.find('ActorModel')
                            ref = nested.get('value') if nested is not None else child.get('ActorModel')
                        if ref in definitions and definitions[ref].tag.startswith('CActor'):
                            self.deaths[ref].add(name)
            elif node.tag == 'CActorAction':
                from .graph_events import inherited
                beams = [link for entry in inherited(definitions, name) for link in entry.findall('Beam')]
                if beams:
                    self.beams[beams[-1].get('value','').replace('##id##', name)].add(name)
        for unit, node in catalog.units.items():
            for entry in node:
                kind = {'AbilArray':'Abil','WeaponArray':'Weapon','BehaviorArray':'Behavior'}.get(entry.tag)
                if kind and entry.get('Link') and entry.get('removed') != '1':
                    self.owners[kind, entry.get('Link')].add(unit)
        for folder in getattr(catalog, 'folders', ()):
            for family in ('Abil','Weapon','Effect','Behavior'):
                for node in read_layer(folder, family):
                    name = node.get('id')
                    if family=='Abil' and not name and node.get('default')=='1':
                        for entry in node.findall('ActorKey'):
                            self.default_keys[node.tag]=entry.get('value') if entry.get('removed')!='1' else None
                    if family=='Abil' and name:
                        if node.get('removed')=='1':
                            self.ability_classes.pop(name,None)
                            self.ability_parents.pop(name,None)
                            self.actor_keys.pop(name,None)
                            self.destinations.pop(name,None)
                        else:
                            self.ability_classes[name]=node.tag
                            if 'parent' in node.attrib:
                                self.ability_parents[name]=node.get('parent')
                            for entry in node.findall('ActorKey'):
                                self.actor_keys[name]=entry.get('value') if entry.get('removed')!='1' else None
                    if not name or node.get('removed') == '1':
                        continue
                    src = (family, name)
                    for child in node:
                        if child.get('removed') == '1':
                            continue
                        if node.tag=='CAbilMorph' and child.tag=='InfoArray' and child.get('Unit'):
                            self.destinations[name].add(child.get('Unit'))
                        dest = child.get('value')
                        if not dest:
                            continue
                        if child.tag == 'ProxyUnit' and family == 'Abil':
                            self.proxy[dest].add(name)
                        if 'Effect' in child.tag and child.tag not in ('AINotifyEffect','EffectHistory'):
                            self.effects['Effect', dest].add(src)
                        if child.tag == 'Behavior' and node.tag == 'CEffectApplyBehavior':
                            self.effects['Behavior', dest].add(src)
                            which = node.find('WhichUnit')
                            if which is not None and which.get('Value') == 'Caster':
                                self.caster_buffs.add(dest)

        for ability, targets in self.destinations.items():
            for unit in self.owners['Abil',ability]:
                self.morphs[unit].update((ability,target) for target in targets)

    def actor_key(self, name):
        original=name
        path=[]
        while name and name not in path and len(path)<64:
            path.append(name)
            if name in self.actor_keys:
                value=self.actor_keys[name]
                return (value.replace('##id##',original) if value else None),path
            if name not in self.ability_classes and name not in self.ability_parents:
                return None,path
            name=self.ability_parents.get(name)
        if not name:
            kind=self.ability_classes.get(original)
            value=self.default_keys.get(kind)
            if value:
                return value.replace('##id##',original),path+[kind]
        return None,path

    def sources(self, starts):
        queue = deque((s, [s]) for s in sorted(starts))
        seen = set()
        found = {}
        while queue and len(seen) < 4096:
            key, path = queue.popleft()
            if key in seen:
                continue
            seen.add(key)
            for unit in sorted(self.owners[key]):
                found.setdefault(unit, ['Unit.'+unit] + ['.'.join(item) for item in reversed(path)])
            if len(path) < 20:
                queue.extend((src, path+[src]) for src in sorted(self.effects[key]) if src not in seen)
        return found

    def candidates(self, machine, role):
        actor = machine.actors[machine.root]
        if role == 'Owner':
            return {n:[n,actor['id']] for n in sorted(self.deaths[actor['id']])}
        triggers = set()
        def collect(rules):
            for rule in rules:
                if rule.get('Send') != 'Create':
                    continue
                event = rule.get('Terms','').split(';')[0].split('.')
                if len(event) < 2:
                    continue
                if event[0] == 'Behavior' and event[1] in self.caster_buffs:
                    triggers.add(('Behavior', event[1]))
                if role == 'Caster' and event[0] == 'Effect':
                    triggers.add(('Effect', event[1]))
        collect(machine.rules[machine.root])
        if role == 'Caster':
            from .graph_events import inherited, rules
            for owner in self.beams[actor['id']]:
                collect(rules(inherited(machine.defs,owner)))
        if role == 'Producer':
            triggers.update(('Abil', name) for name in self.proxy[actor.get('unit')])
        return self.sources(triggers)
