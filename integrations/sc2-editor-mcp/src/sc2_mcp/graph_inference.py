"""Preview-only actor inference. Never promote inferred actors to catalog entries."""
from collections import defaultdict

from .graph_actor_catalog import aliases


class Inference:
    def __init__(self,world):
        self.world=world
        self.m=world.m
        self.log=[]
        self.pending=set()
        self.unresolved_roles=set()

    def index(self):
        from .graph_events import inherited,rules
        catalog=self.world.catalog
        if not hasattr(catalog,'scene_index'):
            writers=defaultdict(set)
            by_alias=defaultdict(set)
            creators=defaultdict(set)
            for name,node in self.m.defs.items():
                for field in ('ImpactSite','LaunchSite'):
                    for slot in node.findall(field):
                        if slot.get('value'):
                            creators[slot.get('value')].add(name)
                if not node.findall('Aliases') and not node.findall('On'):
                    continue
                chain=inherited(self.m.defs,name)
                for alias in aliases(chain):
                    by_alias[alias].add(name)
                for rule in rules(chain):
                    parts=rule.get('Send','').split()
                    if len(parts)==3 and parts[0]=='RefSet' and parts[2]=='::Self' and rule.get('Terms')=='ActorCreation':
                        writers[parts[1]].add(name)
                    if len(parts)>1 and parts[0]=='Create':
                        creators[parts[1]].add(name)
            catalog.scene_index=writers,by_alias,creators
        return catalog.scene_index

    def existing(self,key):
        return [i for i,a in self.m.actors.items()
                if a['alive'] and (a['id']==key or key in a['aliases'])]

    def peer(self,subject,reason,role=None,*,start=False,placeholder=False):
        m=self.m
        if role and role in m.roles:
            return None
        if placeholder and not self.world.options.get('allow_placeholders'):
            return None
        if subject in m.links or len(self.pending)>=8 or len(self.log)>=64:
            return None
        ids=self.existing(subject)
        if len(ids)>1:
            return None
        if ids:
            dst=ids[0]
        else:
            if subject not in m.defs or subject in self.pending or subject==m.actors[m.root]['id']:
                return None
            dst=m.spawn(subject,None)
            a=m.actors[dst]
            a.update(inferred=True,position=list(m.actors[m.root].get('position',[0,0,0])),
                     rotation=[0,0,0],alive=not start)
            if start:
                self.pending.add(subject)
                sender,origin=m.sender,m.origin
                try:
                    m.dispatch(dst,'ActorCreation',{})
                finally:
                    m.sender,m.origin=sender,origin
                    self.pending.remove(subject)
        if role:
            m.roles[role]=dst
        self.log.append(dict(ms=m.clock,actor=dst,definition=subject,role=role,reason=reason,
                             placeholder=placeholder,registration=start))
        return dst

    def sources(self):
        catalog=self.world.catalog
        if not hasattr(catalog,'links'):
            from .graph_scene_links import SceneLinks
            catalog.links=SceneLinks(catalog,self.m.defs)
        return catalog.links

    def participant(self,role,reason,allowed=None,start=False):
        m=self.m
        if role in m.roles:
            uid=m.roles[role]
            return uid if m.actors[uid]['alive'] else None
        if role in self.unresolved_roles:
            return
        links=self.sources()
        unit=self.world.options.get('participants',{}).get(role)
        if role=='Target' and not unit:
            unit=self.world.options.get('unit')
        candidates=links.candidates(m,role) if role!='Sender' else {}
        options={}
        if role=='Owner':
            options={n:p for n,p in candidates.items() if not unit or m.defs[n].get('unitName')==unit}
        else:
            units=[unit] if unit else sorted(candidates)
            for u in units:
                for n in sorted(links.units[u]):
                    if n!=m.actors[m.root]['id'] and (allowed is None or n in allowed):
                        options[n]=candidates.get(u,['Unit.'+u])
        if unit and candidates and unit not in candidates and role in ('Producer','Caster','Target'):
            options={}
        # Prefer the event subject, then the enclosing unit, then a unique live candidate.
        if not unit:
            root=m.actors[m.root]
            live={i:v for i,v in m.actors.items() if i!=m.root and v['alive']
                  and v['class']=='CActorUnit' and
                  (v['id'] in options or (not candidates and role in ('Sender','Target')
                   and (allowed is None or v['id'] in allowed)))}
            preferred=[root.get('subject'),root.get('parent')]
            if role!='Target':
                preferred.append(root.get('creator'))
            dst=next((i for i in preferred if i in live),None)
            if dst is None and len(live)==1:
                dst=next(iter(live))
            if dst is not None:
                name=live[dst]['id']
                m.roles[role]=dst
                self.log.append(dict(reason='scene participant',role=role,actor=dst,definition=name,
                                     evidence='live_instance',path=options.get(name,[name])))
                if start:
                    # A pre-existing producer does not receive a second creation.
                    for rule in m.rules[dst]:
                        parts=rule.get('Send','').split()
                        if (rule.get('Terms')=='ActorCreation' and len(parts)==3
                                and parts[0]=='RefSet' and parts[2]=='::Self'
                                and parts[1].startswith(('::scope.','::global.'))):
                            m.ref_store(dst,parts[1]).setdefault(parts[1],dst)
                return dst
        if len(options)==1:
            name,path=next(iter(options.items()))
            dst=self.peer(name,reason,role,start=start)
            if dst is not None:
                self.log.append(dict(reason='scene participant',role=role,actor=dst,definition=name,
                                     evidence='input_unit' if unit else 'catalog_path',path=path))
            return dst
        self.unresolved_roles.add(role)
        self.log.append(dict(reason='participant required',role=role,candidates=sorted(options)[:32]))
        return None

    def generic(self,reason,role=None):
        slot=role or ('Sender' if reason=='absent message sender' else 'Target')
        dst=self.participant(slot,reason)
        if dst is None and self.world.options.get('allow_placeholders'):
            return self.peer('GenericUnitMinimal',reason,role,placeholder=True)
        return dst

    def quad(self,uid):
        from .graph_events import inherited
        m=self.m
        chain=inherited(m.defs,m.actors[uid]['id'])
        for tag in ('LaunchActor','CenterActor','ImpactActor'):
            fields=[f for node in chain for f in node.findall(tag)]
            if not fields:
                continue
            name=fields[-1].get('value','').replace('##id##',m.actors[uid]['id'])
            if name in m.defs and not any(v['parent']==uid and v['id']==name for v in m.actors.values()):
                dst=m.spawn(name,uid)
                m.post(dst,'ActorCreation',props={'_sender':uid})
                self.log.append(dict(reason=tag,definition=name,actor=dst))

    def cleanup(self,uid,target):
        m=self.m
        if target in m.links or target in m.ref_store(uid,target):
            return None
        if target=='::Main' and m.actors[m.root].get('destroyed'):
            return 'already_destroyed',[]
        if target not in ('_GuideRegion','_GuideQuadSegment','_Snapshot','_SnapshotExtra'):
            return None
        members=[i for i,v in m.actors.items() if v['parent']==uid and target in v['aliases']]
        live=[i for i in members if m.actors[i]['alive']]
        return ('group' if live else 'already_destroyed' if members else 'no_attached_instance'),live

    def signal_gap(self, uid, target, command):
        """Report exact signal listeners and their own global registrations, without binding them."""
        from .graph_events import inherited, rules
        parts=command.split()
        if not target.startswith('::global.') or len(parts)!=2 or parts[0]!='Signal':
            return
        writers=self.index()[0]
        if writers.get(target):
            return
        listeners=[]
        for key,names in sorted(writers.items()):
            if not key.startswith('::global.'):
                continue
            for name in sorted(names):
                for rule in rules(inherited(self.m.defs,name)):
                    event=rule.get('Terms','').partition(';')[0].strip().split('.')
                    if len(event)==3 and event[:2]==['Signal','*'] and event[2]==parts[1]:
                        listeners.append(dict(actor=name,registered=key))
                        break
        self.log.append(dict(reason='unbound global signal',actor=uid,target=target,
                             signal=parts[1],listeners=listeners[:32],ms=self.m.clock))

    def resolve(self,uid,key,action):
        m=self.m
        if not key or key in m.links or key in m.ref_store(uid,key):
            return
        a=m.actors[uid]
        if uid!=m.root:
            if key.startswith('_') and not self.existing(key):
                # Match a shared alias against the owning action's declared launch site.
                names=self.index()[1][key]
                sites=m.defs[a['id']].findall('LaunchSite')
                matched=[n for n in names if any(x.get('value')==n+'LaunchSite' for x in sites)]
                if len(matched)==1:
                    self.peer(matched[0],'LaunchSite + alias '+key,start=True)
            return
        if self.world.options.get('replay_chain') and not key.startswith('::') and not self.existing(key):
            # A trace may begin after the host was born. Restore only a unique
            # unconditional child from its creation rules, retaining the parent.
            children=[]
            for rule in m.rules[uid]:
                parts=rule.get('Send','').split()
                if (rule.get('Terms')=='ActorCreation' and not rule.get('Target') and
                        len(parts)>1 and parts[0]=='Create' and parts[1] in m.defs and
                        (parts[1]==key or parts[1] in self.index()[1][key])):
                    children.append(parts)
            if len(children)==1 and not any(v['parent']==uid and v['id']==children[0][1]
                                            for v in m.actors.values()):
                parts=children[0]
                child=m.spawn(parts[1],uid)
                if len(parts)>2:
                    m.actors[child]['model']=parts[2]
                self.log.append(dict(reason='creation child',actor=child,definition=parts[1],parent=uid))
                sender,origin=m.sender,m.origin
                try:
                    m.dispatch(child,'ActorCreation',{'_sender':uid})
                finally:
                    m.sender,m.origin=sender,origin
                return
        if key=='::Supporter':
            spec=a.get('subjects',{}).get(key,{})
            subject=spec.get('Subject')
            if subject in m.defs:
                self.peer(subject,'Supporter.Subject',spec.get('Scope'))
        elif key=='::Creator':
            if a.get('creator') is not None or a['parent'] is not None:
                return
            candidates=self.index()[2][a['id']]
            a['creator']=(self.peer(next(iter(candidates)),'Create owner') if len(candidates)==1
                          else self.generic('unknown creator'))
        elif key in ('_Unit','_Selectable'):
            if len(self.existing(key))!=1:
                dst=self.generic('required unit alias '+key)
                if dst and key in m.actors[dst]['aliases']:
                    m.links.setdefault(key,dst)
        elif key.startswith(('::scope.','::global.')):
            candidates=self.index()[0][key]
            exact=key.split('.',1)[1]
            if len(candidates)>1 and self.sources().proxy.get(a.get('unit')):
                self.participant('Producer','RefSet '+key,candidates,start=True)
            elif len(candidates)==1 or (exact in candidates and self.world.options.get('allow_placeholders')):
                chosen=exact if exact in candidates else next(iter(candidates))
                self.peer(chosen,'RefSet '+key,start=True,placeholder=len(candidates)>1)
        elif key.startswith('_'):
            candidates=self.index()[1][key]
            exact=key[1:]
            if not self.existing(key) and (len(candidates)==1 or exact in candidates):
                self.peer(exact if exact in candidates else next(iter(candidates)),
                          'required alias '+key,placeholder=len(candidates)>1)
        elif key in m.defs and action.split()[:1]==['Destroy'] and self.world.options.get('allow_placeholders'):
            self.peer(key,'prior instance for cleanup',placeholder=True)

    def before(self,uid,command):
        m=self.m
        if uid!=m.root:
            return
        parts=command.split()
        if len(parts)>=5 and parts[0]=='RefSetFromRequest' and parts[4]=='Find':
            key,subject,role=parts[1:4]
            if (role in m.roles or ' '.join(parts[2:]) in m.requests or parts[-1] in m.requests
                    or key in m.links):
                return
            if subject in ('_Unit','::Main'):
                if self.world.options.get('participants',{}).get(role) or len(self.existing('_Unit'))>1:
                    self.participant(role,'request '+key)
                elif not self.existing('_Unit'):
                    self.generic('request '+key,role)
                elif len(self.existing('_Unit'))==1:
                    m.roles[role]=self.existing('_Unit')[0]
            elif subject in m.defs:
                self.peer(subject,'request '+key,role)
        elif parts and parts[0]=='RefSetFromMsg' and parts[-1]=='::Sender' and m.sender is None:
            m.sender=self.generic('absent message sender') or self.m.actors[uid].get('creator')
        elif len(parts)>1 and parts[0] in ('SetBearingsFrom','SetRotationFrom','Attach'):
            if m.target(uid,parts[1]) is None:
                self.resolve(uid,parts[1],command)

    def prelude(self,events):
        m=self.m
        root=m.root
        if not events or not isinstance(events[0],dict) or events[0].get('event')!='ActorCreation':
            return
        if events[0].get('instance','self')!='self' or any(isinstance(e,dict) and
                str(e.get('event','')).split('.')[0]=='UnitBirth' for e in events):
            return
        rules=m.rules[root]
        needed={x.get('Target') for x in rules if x.get('Terms')=='ActorCreation'
                and x.get('Target') and m.target(root,x.get('Target')) is None}
        if any(x.get('Terms')=='UnitBirth' and x.get('Send','') in {'Create '+k for k in needed} for x in rules):
            self.log.append(dict(ms=0,actor=root,reason='UnitBirth creates required targets'))
            m.dispatch(root,'UnitBirth',{})
            # Place explicit creation after the queued child births at the same timestamp.
            return True
