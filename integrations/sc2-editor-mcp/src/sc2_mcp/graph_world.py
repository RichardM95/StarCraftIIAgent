"""Optional deterministic preview scene. Never installs a game dependency."""
import math
import xml.etree.ElementTree as ET
from .assets import _safe
from .graph_actor_catalog import overlay, field_validators
from .graph_scope import invalid
from .errors import SC2Error

COOP='mods/starcoop/starcoop.sc2mod/base.sc2data/gamedata/'


def xml(data):
    if not data or len(data)>64*1024**2:
        raise SC2Error('actor_catalog_unavailable','Missing or oversized scene catalog')
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise SC2Error('actor_catalog_unavailable','Invalid scene catalog') from exc


def read_layer(folder,family):
    name='Base.SC2Data/GameData/'+family+'Data.xml'
    if not (folder/name).is_file():
        return ()
    path=_safe(folder,name)
    if path.stat().st_size>64*1024**2:
        raise SC2Error('actor_catalog_unavailable',family)
    return xml(path.read_bytes())


def value(node,field,default=None):
    values=node.findall(field)
    return values[-1].get('value',default) if values else default


def scalar(s):
    v=float(s)
    if not math.isfinite(v) or abs(v)>1e7:
        invalid('Invalid scene scalar')
    return v


class SceneCatalog:
    def __init__(self,root,dependencies,reader=None):
        self.folders=(*dependencies,root)
        self.units={}
        self.default_race=None
        self.sounds={}
        self.conditions={}
        self.requirements={}
        self.nodes={}
        self.references={}
        self.validators=field_validators(root,dependencies)
        if reader and hasattr(reader,'prefetch'):
            reader.prefetch([COOP+k+'data.xml' for k in
                             ('actor','sound','unit','validator','requirement','requirementnode')])
        if reader:
            for node in xml(reader.read(COOP+'actordata.xml')):
                name=node.get('id')
                if not name or node.get('removed')=='1':
                    continue
                for i,on in enumerate(node.findall('On')):
                    on.attrib.update(_owner=name,_index=str(i),_source=COOP+'actordata.xml')
                self.references[name]=node
            for node in xml(reader.read(COOP+'sounddata.xml')):
                if node.get('id') and node.get('removed')!='1':
                    self.sounds[node.get('id')]=node
            for node in xml(reader.read(COOP+'unitdata.xml')):
                if node.get('id') and node.get('removed')!='1':
                    self.units[node.get('id')]=node
        self.reference_checks=set()
        self.ref_units=set(self.units)
        self.ref_sounds=set(self.sounds)
        for folder in [*dependencies,root]:
            for family,table in [('Unit',self.units),('Sound',self.sounds),('Validator',self.conditions),
                                 ('Requirement',self.requirements),('RequirementNode',self.nodes)]:
                for node in read_layer(folder,family):
                    name=node.get('id')
                    if not name:
                        if family=='Unit' and node.tag=='CUnit' and node.get('default')=='1':
                            self.default_race=value(node,'Race',self.default_race)
                        continue
                    if node.get('removed')=='1':
                        table.pop(name,None)
                    elif (name in table and not (family=='Sound' and name in self.ref_sounds)
                          and not (family=='Unit' and name in self.ref_units)):
                        prev=table[name]
                        merged=ET.Element(node.tag,{**prev.attrib,**node.attrib})
                        merged.extend(prev)
                        merged.extend(node)
                        table[name]=merged
                    else:
                        table[name]=node
                        if family=='Unit':
                            self.ref_units.discard(name)
                        if family=='Sound':
                            self.ref_sounds.discard(name)

        if reader:
            for family,table in [('validator',self.conditions),('requirement',self.requirements),
                                 ('requirementnode',self.nodes)]:
                for item in xml(reader.read(COOP+family+'data.xml')):
                    key=item.get('id')
                    if key and key not in table and item.get('removed')!='1':
                        table[key]=item
                        self.reference_checks.add((family,key))

    def select_references(self,reader,active,ids):
        """Import named StarCoop definitions and direct construction dependencies."""
        tables={'Actor':self.references,'Sound':self.sounds,'Validator':self.conditions}
        if not isinstance(ids,list) or not 1<=len(ids)<=64:
            invalid('Expected 1 to 64 reference IDs')
        pending=[]
        for key in ids:
            if not isinstance(key,str) or len(key)>160:
                invalid('Invalid reference ID')
            family,_,name=key.partition(':')
            if family not in tables or not name or ':' in name:
                invalid('Expected Actor, Sound or Validator and ID')
            pending.append((family,name))
        if hasattr(reader,'prefetch'):
            families={family.lower() for family,name in pending}
            if 'actor' in families:
                families.add('sound')
            reader.prefetch([COOP+k+'data.xml' for k in sorted(families)])
        # Unit dependencies belong to selected validators, not arbitrary user IDs.
        tables['Unit']=self.units
        sources={}
        seen={}
        while pending:
            family,name=pending.pop()
            key=family+':'+name
            if key in seen:
                continue
            if len(seen)>=512:
                invalid('Reference dependency limit exceeded')
            if name in tables[family] or (family=='Actor' and name in active):
                seen[key]='active'
                continue
            path=COOP+family.lower()+'data.xml'
            if family not in sources:
                sources[family]={x.get('id'):x for x in xml(reader.read(path)) if x.get('id')}
            node=sources[family].get(name)
            if node is None or node.get('removed')=='1':
                seen[key]='missing'
                continue
            tables[family][name]=node
            seen[key]=path
            if node.get('parent'):
                pending.append((family,node.get('parent')))
            if family=='Actor':
                for i,on in enumerate(node.findall('On')):
                    on.attrib.update(_owner=name,_index=str(i),_source=path)
                    words=on.get('Send','').split()
                    if len(words)==2 and words[0]=='Create':
                        pending.append(('Actor',words[1]))
                for sound in node.findall('Sound'):
                    if sound.get('value'):
                        pending.append(('Sound',sound.get('value')))
            elif family=='Sound':
                self.ref_sounds.add(name)
            elif family=='Unit':
                self.ref_units.add(name)
            else:
                self.reference_checks.add(('validator',name))
                if node.tag=='CValidatorUnitType' and value(node,'Value'):
                    pending.append(('Unit',value(node,'Value')))
        self.reference_sources=seen
        return seen

    def unit(self,name):
        fields={}
        seen=set()
        while name and name in self.units and name not in seen and len(seen)<64:
            seen.add(name)
            node=self.units[name]
            for tag in ('Height','Radius'):
                s=value(node,tag)
                if s is not None and tag not in fields:
                    try:
                        fields[tag]=scalar(s)
                    except ValueError:
                        pass
            name=node.get('parent')
        return fields


    def requirement(self,name,upgrades):
        node=self.requirements.get(name)
        if node is None:
            return
        links={a.get('index'):a.get('Link') for a in node.findall('NodeArray')}
        link=links.get('Use',links.get('Show'))
        budget=128

        def evaluate(key,path):
            nonlocal budget
            budget-=1
            item=self.nodes.get(key)
            if item is None or key in path or len(path)>=24 or budget<0:
                return
            kind=item.tag.removeprefix('CRequirement')
            if kind=='Const':
                raw=value(item,'Value','')
                if raw.isdecimal() and len(raw)<10:
                    return int(raw)
            if kind=='CountUpgrade':
                count=item.find('Count')
                if count is not None and count.get('State')=='CompleteOnly' and count.get('Link'):
                    return upgrades.get(count.get('Link'),0)
            args=[evaluate(x.get('value'),path+(key,)) for x in overlay([item],'OperandArray')]
            if not args or None in args:
                return
            if kind=='Or':
                return any(args)
            if kind=='And':
                return all(args)
            if kind=='Not' and len(args)==1:
                return not args[0]
            if len(args)==2:
                a,b=args
                return {'Eq':a==b,'NE':a!=b,'GT':a>b,'GE':a>=b,'LT':a<b,'LE':a<=b}.get(kind)
        answer=evaluate(link,())
        if answer is not None:
            return bool(answer)

    def assets(self,name):
        seen=set()
        while name in self.sounds and name not in seen and len(seen)<64:
            seen.add(name)
            node=self.sounds[name]
            assets=[x.get('File') for x in overlay([node],'AssetArray') if x.get('File')]
            if assets:
                return assets[:64]
            name=node.get('parent')
        return []


class World:
    def __init__(self,machine,catalog,options):
        self.m=machine
        self.catalog=catalog
        self.options=options
        self.inference=None
        self.audio=[]
        self.dependencies={}
        self.queries=[]
        self.watches={}
        self.impacts=[]
        self.forces={}
        self.bodies={}
        self.budget=0
        machine.validators=catalog.validators
        machine.world=self
        if not isinstance(options,dict) or set(options)-{
                'observed_only','auto_context','replay_chain','starcoop_reference','reference_ids','infer_scene','mix_audio','audition','sound_bindings','seed','participants','allow_placeholders','preview_defaults','requirements','upgrades','unit_flags','sound_durations','bodies','spatial','unit','creep'}:
            invalid('Invalid world options')
        for key in ('observed_only','auto_context','replay_chain','starcoop_reference','preview_defaults','infer_scene','spatial','creep','mix_audio'):
            if key in options and type(options[key]) is not bool:
                invalid('Expected world booleans')
        if 'unit' in options and (not isinstance(options['unit'],str) or options['unit'] not in catalog.units):
            invalid('Unknown scene unit')
        from .graph_sound_scene import validate
        validate(options,catalog)
        self.seed=options.get('seed',0)
        if type(self.seed) is not int or not 0<=self.seed<2**32:
            invalid('Expected an unsigned 32-bit seed')
        self.rolls=0
        self.condition_count=0
        participants=options.get('participants',{})
        if (not isinstance(participants,dict) or set(participants)-{'Caster','Target','Owner','Producer','Sender'}
                or any(not isinstance(unit,str) or unit not in catalog.units for unit in participants.values())
                or type(options.get('allow_placeholders',False)) is not bool):
            invalid('Expected catalog unit IDs for scene participants')
        if options.get('observed_only'):
            if any(options.get(k) for k in ('preview_defaults','allow_placeholders','audition','sound_bindings')):
                invalid('Observed replay excludes preview defaults, placeholders and auditions')
            options=self.options={**options,'auto_context':True,'preview_defaults':False}
        if options.get('auto_context'):
            options=self.options={**options,'replay_chain':True}
        if options.get('replay_chain'):
            options=self.options={**options,'infer_scene':True,'spatial':options.get('spatial',True)}
        if options.get('infer_scene'):
            from .graph_inference import Inference
            self.inference=Inference(self)
            if not options.get('observed_only'):
                machine.actors[machine.root].setdefault('position',[0,0,0])
            for key,v in [('unit_flags',[]),('upgrades',{}),('preview_defaults',True),('creep',False)]:
                if key not in options and not options.get('observed_only'):
                    self.options={**self.options,key:v}
                    self.inference.log.append(dict(reason='preview default',field=key,value=v))
            options=self.options
        req=options.get('requirements',{})
        if not isinstance(req,dict) or any(type(v) is not bool for v in req.values()):
            invalid('Expected boolean requirement results')
        upgrades=options.get('upgrades',{})
        if not isinstance(upgrades,dict) or any(type(v) is not int or not 0<=v<=100000 for v in upgrades.values()):
            invalid('Expected completed upgrade counts')
        flags=options.get('unit_flags',[])
        if not isinstance(flags,list) or not all(isinstance(x,str) for x in flags):
            invalid('Expected unit flags')
        durations=options.get('sound_durations',{})
        if not isinstance(durations,dict) or any(type(v) is not int or not 0<v<=600000 for v in durations.values()):
            invalid('Expected sound durations in ms')
        bodies=options.get('bodies',{})
        if not isinstance(bodies,dict) or len(bodies)>32:
            invalid('Expected at most 32 bodies')
        for label,b in bodies.items():
            if label not in machine.labels or not isinstance(b,dict) or set(b)-{'velocity','mass','bounce','gravity'}:
                invalid('Unknown physics body')
            uid=machine.labels[label]
            vel=b.get('velocity',[0,0,0])
            nums=[b.get('mass',1),b.get('bounce',.3),b.get('gravity',0)]
            if (not isinstance(vel,list) or len(vel)!=3 or
                    any(type(v) not in (int,float) or not abs(v)<=10000 for v in vel+nums)
                    or not .001<=nums[0] or not 0<=nums[1]<=1 or 'position' not in machine.actors[uid]):
                invalid('Invalid mass, bounce, velocity or missing initial position')
            self.bodies[uid]=dict(velocity=vel[:],mass=nums[0],bounce=nums[1],gravity=nums[2])

    def chance(self,uid,threshold):
        import hashlib
        self.rolls+=1
        key=f'{self.seed}/{self.m.actors[uid]["id"]}/{self.m.clock}/{self.rolls}'
        roll=int.from_bytes(hashlib.sha256(key.encode()).digest()[:4],'big')*100/2**32
        self.inference.log.append(dict(reason='seeded roll',ms=self.m.clock,actor=uid,roll=roll,threshold=threshold))
        return roll<threshold

    def prepare(self,uid,props):
        a=self.m.actors[uid]
        parent=self.m.actors.get(a['parent'],{})
        name=a.get('unit') or parent.get('unit')
        if uid==self.m.root:
            name=self.options.get('unit',name)
        if name:
            a['unit']=name
            if name in self.catalog.ref_units:
                a['unit_source']='starcoop_reference'
        if self.options.get('preview_defaults'):
            if not name and a['class']=='CActorUnit' and a['id'] in self.catalog.units:
                name=a['unit']=a['id']
                a['assumed_unit']=True
            if 'FlyerHelper All' not in props.get('facts',{}) and 'FlyerHelper All' not in self.m.facts:
                props.setdefault('FlyerHelper',{}).setdefault('All',False)
            if 'Option Shadow Low' not in props.get('facts',{}) and 'Option Shadow Low' not in self.m.facts:
                props.setdefault('Option',{}).setdefault('Shadow Low',False)
            props.setdefault('facts',{}).setdefault('ModelIsLowQuality',self.m.facts.get('ModelIsLowQuality',False))
            props['facts'].setdefault('UnitWalking',self.m.facts.get('UnitWalking',False))
            if name in self.catalog.units or a['class']=='CActorUnit':
                fields=self.catalog.unit(name)
                if 'Height' not in fields:
                    fields['Height']=0.
                    a['assumed_height']=True
                props['unit_fields']={**fields,**props.get('unit_fields',{})}
        if 'creep' in self.options:
            props.setdefault('facts',{}).setdefault('CreepIntersects',self.options['creep'])

    def check(self,test,arg,actor,seen=()):
        self.condition_count+=1
        if self.condition_count>50000:
            raise SC2Error('actor_budget','Validator evaluation limit')
        node=self.catalog.conditions.get(arg)
        if node is None or node.get('parent'):
            return
        if arg in seen or len(seen)>12:
            return
        if self.options.get('replay_chain'):
            from .graph_runtime import validator
            result=validator(self,node,actor)
            if result is not None:
                return result
        if node.tag=='CValidatorCombine':
            mode=value(node,'Type','Or')
            values=[self.check(test,item.get('value'),actor,seen+(arg,)) for item in overlay([node],'CombineArray')]
            if values and mode=='Or':
                return True if True in values else None if None in values else False
            if values and mode=='And':
                return False if False in values else None if None in values else True
        if node.tag=='CValidatorPlayerRequirement' and test in ('ValidateUnit','ValidatePlayer'):
            result=self.options.get('requirements',{}).get(value(node,'Value'))
            if result is None and 'upgrades' in self.options:
                result=self.catalog.requirement(value(node,'Value'),self.options['upgrades'])
            if result is not None:
                return result==(value(node,'Find','0')=='1')
        if node.tag=='CValidatorUnitFilters' and 'unit_flags' in self.options:
            wanted,_,excluded=value(node,'Filters','').partition(';')
            flags=set(self.options['unit_flags'])
            positive=set(wanted.split(','))-{'','-'}
            negative=set(excluded.split(','))-{'','-'}
            return positive<=flags and not negative.intersection(flags)
        if node.tag=='CValidatorUnitType' and value(node,'Value'):
            if actor.get('unit'):
                return actor['unit']==value(node,'Value')
            if self.inference and not self.options.get('observed_only'):
                self.inference.log.append(dict(reason='unspecified unit type',validator=arg,assumed=False))
                return False
        if node.tag=='CValidatorLocationCreep' and test=='ValidateUnit':
            return self.options.get('creep')

    def created(self,uid):
        a=self.m.actors[uid]
        node=self.m.defs[a['id']]
        sites=node.findall('HostSiteOps')
        if (a['parent'] is not None and sites and sites[-1].get('Ops')=='SOpBasicScopeFollow'
                and 'position' not in a and 'position' in self.m.actors[a['parent']]):
            a['position']=self.m.actors[a['parent']]['position'][:]
            a['follow']=a['parent']
        if a['class']=='CActorSound':
            self.start_sound(uid,a.get('sound',a['id']))
        if a['class'].startswith('CActorForce'):
            from .graph_events import inherited
            chain=inherited(self.m.defs,a['id'])
            node=ET.Element('Force')
            for part in chain:
                node.extend(part)
            parent=self.m.actors.get(a['parent'],{})
            origin=a.get('position',parent.get('position'))
            def offset(tag,start):
                ops=node.findall(tag)
                point=list(start)
                for name in (ops[-1].get('Ops','').split() if ops else []):
                    operation=self.m.defs.get(name)
                    if name=='SOpShadow':
                        point[2]=0
                    elif operation is not None and operation.tag=='CActorSiteOpLocalOffset':
                        delta=[scalar(x) for x in value(operation,'LocalOffset','0,0,0').split(',')]
                        if len(delta)==3:
                            point=[x+y for x,y in zip(point,delta)]
                return point
            center=offset('HostSiteOps',origin) if origin is not None else None
            end=offset('HostEndSiteOps',center) if center is not None else None
            self.forces[uid]=dict(origin=center,end=end,start=self.m.clock,
                                  duration=scalar(value(node,'Duration','0'))*1000,
                                  radius=scalar(value(node,'Radius','0').split(',')[0]),
                                  magnitude=scalar(value(node,'Magnitude','0').split(',')[0]))

    def start_sound(self,uid,sound):
        actor=self.m.actors[uid]
        template=actor.get('sound','##id##') if actor['class']=='CActorSound' else sound
        sound=(sound or '').replace('##id##',actor['id']).replace('##unitName##',actor.get('unit',''))
        from .graph_sound_scene import explain,audition
        requested=sound
        original=self.catalog.assets(requested)
        binding=dict(template=template,requested=requested,owner=actor.get('payload'),
                     status='indexed' if original else 'empty' if not requested else
                            'no_assets' if requested in getattr(self.catalog,'sounds',{}) else 'missing_definition')
        if self.options.get('auto_context') and requested and not original:
            key=('Sound',requested,actor['id'])
            if len(self.dependencies)<512:
                self.dependencies.setdefault(key,dict(kind='Sound',id=requested,status=binding['status'],
                    actor=uid,definition=actor['id'],owner=binding['owner'],ms=self.m.clock))
        override=self.options.get('sound_bindings',{}).get(actor['id'])
        sound=override or requested
        files=self.catalog.assets(sound) if override else original
        source='starcoop_reference' if sound in self.catalog.ref_sounds else 'active'
        evidence=actor.get('payload')
        if override:
            source='explicit_binding'
        if not files:
            source='unresolved'
            evidence=explain(self,uid,requested)
            if self.options.get('audition'):
                example,match=audition(self,uid,requested,evidence)
                if example:
                    sound=example
                    files=self.catalog.assets(sound)
                    evidence['example']=match
                    source='audition'
        duration=self.options.get('sound_durations',{}).get(sound)
        if duration and self.m.actors[uid]['class']=='CActorSound':
            self.m.actors[uid]['sound_token']=len(self.audio)
            self.m.post(uid,'SoundDone',duration,dict(facts={'SoundIsFinalSound':True},sound_token=len(self.audio)))
        self.audio.append(dict(actor=uid,sound=sound,start_ms=self.m.clock,assets=files,
                               source=source,requested=requested,evidence=evidence,binding=binding,
                               curves={}))

    def stop(self,uid):
        self.m.actors[uid].pop('sound_token',None)
        self.forces.pop(uid,None)
        for cue in self.audio:
            if cue['actor']==uid and 'end_ms' not in cue:
                cue['end_ms']=self.m.clock

    def sound(self,uid,command,args):
        if command=='PlayUnitSound':
            a=self.m.actors[uid]
            self.start_sound(uid,a.get('unit_sounds',{}).get(args[0],args[0]))
            return
        points=[]
        for pair in args[1].split(','):
            v,t=pair.split('@')
            points.append([self.m.clock+scalar(t),scalar(v)])
        for cue in reversed(self.audio):
            if cue['actor']==uid and 'end_ms' not in cue:
                cue['curves'][command]=dict(mode=args[0],points=sorted(points))
                return
        self.m.defer(uid,'missing_sound_instance',command)

    def watch(self,uid,args):
        if not self.options.get('spatial'):
            return
        a=self.m.actors[uid]
        node=self.m.defs[a['id']]
        radius=value(node,'Radius')
        responses=[self.m.defs.get(k) for k in args[:2]]
        if (not radius or 'position' not in a or args[2:]!=['AgainstRadiusGame']
                or any(n is None or n.tag!='CActorQueryResponse' for n in responses)):
            self.m.defer(uid,'unsupported_query_region',args)
            return
        subject=responses[0].find('Subject')
        if (subject is None or subject.get('Filters')!='Snapshot,Unit,Missile'
                or subject.get('Terms','') not in ('','ValidateUnit TargetIsVisible IncludeDerivedSnapshot System_Snapshot_Dummy')):
            self.m.defer(uid,'unsupported_query_subject',args)
            return
        self.watches[uid]=dict(radius=scalar(radius),responses=responses,hits=set(),unknown=set(),
                               visibility=bool(subject.get('Terms')))

    def refresh(self):
        m=self.m
        for uid,query in list(self.watches.items()):
            a=m.actors[uid]
            hits=set()
            if a.get('follow') is not None:
                a['position']=m.actors[a['follow']]['position'][:]
            if a['alive']:
                for dst,b in m.actors.items():
                    if not b['alive'] or dst==uid or b['class'] not in ('CActorUnit','CActorMissile','CActorSnapshot'):
                        continue
                    if 'position' not in b or query['visibility'] and 'target_visible' not in b:
                        if dst not in query['unknown']:
                            m.defer(uid,'query_needs_position_or_visibility',dst)
                            query['unknown'].add(dst)
                        continue
                    if query['visibility'] and not b['target_visible']:
                        continue
                    radius=b.get('game_radius',0)
                    if math.dist(a['position'][:2],b['position'][:2])<=query['radius']+radius:
                        hits.add(dst)
            for entering,targets in [(False,query['hits']-hits),(True,hits-query['hits'])]:
                node=query['responses'][0 if entering else 1]
                for dst in sorted(targets):
                    self.budget+=1
                    if self.budget>2000000 or len(self.queries)>=4096:
                        raise SC2Error('actor_budget','Query work limit')
                    if not m.actors[dst]['alive']:
                        continue
                    self.queries.append(dict(actor=uid,ms=m.clock,response=node.get('id'),hits=[dst]))
                    for action in node.findall('OnResponse'):
                        command=action.get('Send','')
                        if command.startswith('StatusSet ') or command.startswith('RefClear '):
                            m.send(dst,command,{})
                        elif command.startswith('RefSet ') and command.endswith(' ::QueryDirector'):
                            m.bind(dst,command.split()[1],uid)
                        else:
                            m.defer(uid,'unsupported_query_response',command)
            query['hits']=hits
            if not a['alive']:
                del self.watches[uid]

    def query(self,uid,command,args):
        if not self.options.get('spatial'):
            return False
        m=self.m
        src=uid if command=='QueryRadius' else m.target(uid,args[0])
        response=m.defs.get(args[1])
        if src is None or response is None or response.tag!='CActorQueryResponse':
            return False
        center=m.actors[src].get('position')
        radius=scalar(args[0]) if command=='QueryRadius' else scalar(value(m.defs[m.actors[src]['id']],'Radius','-1'))
        if center is None or radius<0 or args[2:] not in ([],['AgainstCenter']):
            return False
        subject=response.find('Subject')
        if subject is None or subject.get('Filters')!='Doodad':
            return False
        term=subject.get('Terms','')
        if term and not term.startswith('ScopeContains '):
            return False
        hits=[]
        responses=[]
        for dst,b in list(m.actors.items()):
            if not b['alive'] or dst==src or ('Doodad' not in b['class'] and '_Doodad' not in b['aliases']):
                continue
            if 'position' not in b:
                m.defer(uid,'missing_query_position',dst)
                continue
            if math.dist(center[:2],b['position'][:2])>radius:
                continue
            if term and term.split(' ',1)[1] not in b['aliases']:
                continue
            hits.append(dst)
            for action in response.findall('OnResponse'):
                target=action.get('Target','')
                send=action.get('Send','')
                receivers=[dst] if target in ('','::Self',b['id'],*b['aliases']) else [
                    k for k,v in m.actors.items() if v['alive'] and v['parent']==dst and
                    (target==v['id'] or target in v['aliases'])]
                responses.append(dict(subject=dst,target=target,send=send,receivers=receivers))
                if len(receivers)!=1:
                    m.defer(uid,'ambiguous_response_target' if receivers else 'missing_response_target',target)
                    continue
                recipient=receivers[0]
                if send=='DoodadPreserve':
                    m.actors[recipient]['properties']['preserved']=True
                elif send.startswith('Signal '):
                    m.post(recipient,'Signal.*.'+send.split(' ',1)[1],props={'_sender':uid})
                else:
                    m.defer(uid,'unsupported_query_response',send)
        self.queries.append(dict(actor=uid,ms=m.clock,response=args[1],radius=radius,hits=hits,responses=responses))
        return True

    def impulse(self,uid,command,props):
        event=props.get('impulse')
        if not event:
            return
        dst=self.m.labels.get(event['body'])
        if dst not in self.bodies or not self.m.actors[dst]['alive']:
            self.m.defer(uid,'missing_physics_body',event['body'])
            return
        if not self.m.actors[dst]['properties'].get('physics_enabled',True):
            return
        body=self.bodies[dst]
        for i,v in enumerate(event['vector']):
            body['velocity'][i]+=v/body['mass']
        self.impacts.append(dict(actor=dst,source=uid,ms=self.m.clock,command=command,vector=event['vector']))

    def force(self,uid,command,args):
        if uid not in self.forces:
            return
        key='radius' if command=='ForceSetRadius' else 'magnitude'
        f=self.forces[uid]
        duration=scalar(args[1])*1000 if len(args)>1 else 0
        goal=scalar(args[0])
        if duration>0:
            f[key+'_ramp']=[self.m.clock,duration,f[key],goal]
        else:
            f[key]=goal
            f.pop(key+'_ramp',None)

    def tick(self,ms):
        begin=self.m.clock
        if ms<=begin or not (self.bodies or self.forces):
            return
        count=math.ceil((ms-begin)/16) if self.bodies else 1
        self.budget+=count*max(1,len(self.bodies))*max(1,len(self.forces))
        if self.budget>2000000:
            raise SC2Error('actor_budget','Physics work limit')
        dt=(ms-begin)/count/1000
        for i in range(count):
            now=begin+1000*dt*(i+1)
            for uid,f in list(self.forces.items()):
                if f['duration'] and now-f['start']>=f['duration']:
                    self.forces.pop(uid)
                    continue
                for key in ('radius','magnitude'):
                    ramp=f.get(key+'_ramp')
                    if ramp:
                        start,duration,v,goal=ramp
                        f[key]=v+(goal-v)*min(1,(now-start)/duration)
            for uid,b in self.bodies.items():
                a=self.m.actors[uid]
                if not a['alive'] or not a['properties'].get('physics_enabled',True):
                    continue
                pos=a['position']
                vel=b['velocity']
                if pos[2]>0 or vel[2]!=0 or b['gravity']<0:
                    vel[2]-=dt*b['gravity']
                for src,f in self.forces.items():
                    origin=f['origin']
                    if not origin or src==uid:
                        continue
                    z0,z1=sorted((origin[2],f['end'][2]))
                    if z1>z0 and not z0<=pos[2]<z1:
                        continue
                    distance=math.dist(pos[:2],origin[:2])
                    if 0<distance<=f['radius']:
                        for j in (0,1):
                            vel[j]+=dt*f['magnitude']*(pos[j]-origin[j])/(distance*b['mass'])
                for j in range(3):
                    pos[j]+=vel[j]*dt
                if pos[2]<=0 and vel[2]<0:
                    pos[2]=0
                    if vel[2]<-.01 and len(self.impacts)<512:
                        self.impacts.append(dict(actor=uid,ms=round(now),speed=-vel[2]))
                    vel[2]=max(0,-vel[2]*b['bounce'])
                    if vel[2]<=dt*abs(b['gravity']):
                        vel[2]=0.

    def result(self):
        return dict(dependencies=list(self.dependencies.values()),inference=self.inference.log if self.inference else [],audio=self.audio,queries=self.queries,forces=self.forces,bodies=self.bodies,
                    impacts=self.impacts,options=self.options,engine_rendered=False,
                    reference_sources=getattr(self.catalog,'reference_sources',{}))
