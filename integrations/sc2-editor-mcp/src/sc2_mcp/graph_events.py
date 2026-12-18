"""Deterministic, bounded local Actor event replay. External engine facts are explicit."""
from heapq import heappop, heappush
from itertools import count
import math
import re
import shlex

from .errors import SC2Error
from .graph_actor_catalog import field_validators, catalog, overlay, aliases, key as source_key
from .graph_scope import Scope, MAPS, STRINGS


def matches(pattern,event):
    a,b=pattern.split('.'),event.split('.')
    return len(a)<=len(b) and all(x=='*' or x==y for x,y in zip(a,b))


def number(value):
    v=float(value)
    if not math.isfinite(v) or abs(v)>1000000:
        raise ValueError('Actor numeric range')
    return v


def split(text):
    return shlex.split(text,comments=False,posix=False)


def inherited(defs,name):
    seen=set()
    chain=[]
    while name in defs:
        if name in seen or len(chain)>=64:
            raise SC2Error('invalid_actor','Actor inheritance cycle')
        seen.add(name)
        node=defs[name]
        chain.append(node)
        name=node.get('parent')
    return list(reversed(chain))


def rules(chain):
    return [on for on in overlay(chain,'On') if on.get('Terms')]


class Machine(Scope):
    def __init__(self,defs,name,*,facts=None,durations=None):
        if name not in defs:
            raise SC2Error('actor_definition_unavailable',name)
        self.defs=defs
        self.facts=facts or {}
        self.durations=durations if durations is not None else {}
        self.queue=[]
        self.event_id=None
        self.event_count=0
        self.serial=count()
        self.actors={}
        self.rules={}
        self.trace=[]
        self.world=None
        self.origin=None
        self.external=[]
        self.deferred_count=0
        self.clock=0
        self.steps=0
        self.init_scope()
        self.root=self.spawn(name,None)

    def spawn(self,name,parent):
        if len(self.actors)>=128:
            raise SC2Error('actor_budget','Actor instance limit')
        chain=inherited(self.defs,name)
        uid=str(len(self.actors))
        model=name
        for node in chain:
            fields=node.findall('Model')
            field=fields[-1] if fields else node.find('Model')
            if field is not None:
                model=field.get('value',model)
        self.actors[uid]=dict(id=name,parent=parent,alive=False,model=model,base_model=model,
                              texture=None,visible=True,opacity=1.,tint=[1.,1.,1.],scale=[1.,1.,1.],
                              timers={},status={},anims={},groups=[],refs={},aliases=aliases(chain),brackets={},
                              properties={},transitions={})
        self.actors[uid]['class']=getattr(chain[-1],'tag','') if chain else ''
        a=self.actors[uid]
        for node in chain:
            if not hasattr(node,'attrib'):
                continue
            if node.get('unitName'):
                a['unit']=node.get('unitName')
            for field in ('Host','Supporter','Sound','SoundArray'):
                for entry in node.findall(field):
                    if field=='SoundArray':
                        a.setdefault('unit_sounds',{})[entry.get('index')]=entry.get('value','')
                    elif field=='Sound':
                        a['sound']=entry.get('value')
                    elif entry.get('Subject'):
                        a.setdefault('subjects',{})['::'+field]=dict(entry.attrib)
        if self.world and name in self.world.catalog.references and self.defs[name] is self.world.catalog.references[name]:
            a['source']='starcoop_reference'
        self.rules[uid]=rules(chain)
        return uid

    def post(self,uid,event,delay=0,props=None):
        if len(self.queue)>=4096:
            raise SC2Error('actor_budget','Actor event queue limit')
        if self.event_id is not None:
            props={**(props or {}),'_cause':self.event_id}
        heappush(self.queue,(self.clock+max(0,delay),next(self.serial),uid,event,props or {}))

    def defer(self,uid,reason,detail):
        self.deferred_count+=1
        if len(self.external)<256:
            self.external.append(dict(ms=self.clock,actor=uid,reason=reason,detail=detail))

    def condition(self,uid,term,props):
        a=self.actors[uid]
        negate=term.startswith('!')
        text=term.lstrip('!')
        fields=text.split()
        if not fields:
            return True
        test=fields[0]
        arg=' '.join(fields[1:])
        dynamic=self.predicate(uid,test,arg,props)
        if dynamic is not None:
            result=dynamic
        elif test in ('AnimName','TimerName','ModelEventName','AnimBracketExitReason') and test in props:
            result=props.get(test)==arg
        elif test=='HasStatus':
            result=bool(a['status'].get(arg))
        elif test=='IsStatus' and len(fields)==3:
            result=str(a['status'].get(fields[1],0))==fields[2]
        elif text in props.get('facts',{}):
            result=props['facts'][text]
        elif text in self.facts:
            result=self.facts[text]
        else:
            if self.world and self.world.options.get('replay_chain') and self.world.options.get('preview_defaults'):
                from .graph_runtime import preview
                assumed=preview(self.world,uid,text)
                if assumed is not None:
                    return assumed!=negate
            self.defer(uid,'requires_fact',term)
            return False
        return bool(result)!=negate

    def play(self,uid,name,clip,loop):
        a=self.actors[uid]
        token=next(self.serial)
        a['anims'][name]=dict(clip=clip,started=self.clock,loop=loop,token=token)
        duration=self.durations.get(a['model'],{}).get(clip)
        if duration is not None and not loop:
            self.post(uid,'AnimDone',max(1,int(number(duration))),dict(AnimName=name,token=token))

    def transition(self,a,key,value,ms):
        a['transitions'].pop(key,None)
        if ms<=0:
            a[key]=value
        else:
            a['transitions'][key]=(self.clock,ms,a[key],value)

    def tick(self,ms):
        if self.world:
            self.world.tick(ms)
        self.clock=ms
        for a in self.actors.values():
            for k,(start,duration,b,e) in list(a['transitions'].items()):
                f=min(1.,(ms-start)/duration)
                a[k]=[x+(y-x)*f for x,y in zip(b,e)] if isinstance(b,list) else b+(e-b)*f
                if f==1.:
                    del a['transitions'][k]

    def send(self,uid,text,props):
        a=self.actors[uid]
        command,*args=split(text.replace('{','').replace('}',''))
        if command=='AnimBracketStart' and args==['$BSD']:
            args=['BSD','Birth','Stand','Death']
        first=args[0] if args else ''
        if command in ('Create','CreateCopy'):
            if not first:
                if not a['alive']:
                    self.post(uid,'ActorCreation')
            elif first in self.defs:
                child=self.spawn(first,uid)
                instance=self.actors[child]
                if len(args)>1 and instance['class']=='CActorSound':
                    instance['sound']=args[1]
                    instance['payload']=dict(owner=a['id'],slot='Create',sound=args[1])
                if len(args)>1 and instance['class']=='CActorModel':
                    instance['model']=args[1]
                self.post(child,'ActorCreation',props={'_sender':uid})
            else:
                self.engine.append(dict(ms=self.clock,actor=uid,command=command,args=args,
                                        pending='missing_definition'))
                self.defer(uid,'external_create',text)
        elif command=='Destroy':
            self.post(uid,'ActorDestruction')
        elif command=='Signal':
            self.post(uid,'Signal.*.'+first,props={'_sender':self.origin})
        elif command=='TimerSet':
            delay=max(1,round(number(first.split(',')[0])*1000))
            key=args[1] if len(args)>1 else ''
            token=next(self.serial)
            a['timers'][key]=token
            self.post(uid,'TimerExpired',delay,dict(TimerName=key,token=token))
        elif command=='TimerKill':
            a['timers'].pop(first,None)
        elif command in ('StatusSet','StatusIncrement','StatusDecrement'):
            old=a['status'].get(first,0)
            v=int(number(args[1])) if len(args)>1 else 1
            new=v if command=='StatusSet' else old+(v if command=='StatusIncrement' else -v)
            a['status'][first]=new
            if new!=old:
                self.post(uid,command+'.*.'+first)
        elif command in ('ModelSwap','TextureSelectById'):
            if len(args)!=1:
                self.defer(uid,'unsupported_arguments',text)
                return
            if command=='ModelSwap':
                a.update(model=first,texture=None)
            else:
                a['texture']=first
        elif command.startswith('$') or command=='AnimPlay':
            clip=command[1:] if command.startswith('$') else args[1]
            self.play(uid,clip if command.startswith('$') else first,clip,'PlayForever' in args)
        elif command in ('AnimSetTime','AnimSetTimeScale','AnimSetTimeScaleAbsolute','AnimSetPaused','AnimSetPausedAll'):
            for key,item in a['anims'].items():
                if command!='AnimSetPausedAll' and first!=key:
                    continue
                speed=item.get('speed',1.)
                elapsed=item.get('position',0.)+(self.clock-item['started'])*speed
                if command=='AnimSetTime':
                    elapsed=number(args[1])*1000
                elif command.startswith('AnimSetTimeScale'):
                    speed=max(0.,number(args[1]))
                else:
                    pause=first if command=='AnimSetPausedAll' else args[1] if len(args)>1 else '1'
                    speed=0. if pause!='0' else 1.
                token=next(self.serial)
                item.update(token=token,speed=speed,position=elapsed,started=self.clock)
                duration=self.durations.get(a['model'],{}).get(item['clip'])
                if speed>0 and duration and not item['loop']:
                    self.post(uid,'AnimDone',max(1,round((duration-elapsed)/speed)),dict(AnimName=key,token=token))
        elif command=='AnimClear':
            a['anims'].pop(first,None)
        elif command=='AnimBracketStart':
            a['brackets'][first]=args[1:4]
            self.play(uid,first,args[1],False)
        elif command in ('AnimBracketStop','AnimBracketClear'):
            bracket=a['brackets'].pop(first,None)
            a['anims'].pop(first,None)
            if bracket and len(bracket)>2 and command=='AnimBracketStop':
                self.play(uid,first,bracket[2],False)
        elif command in ('AnimGroupApply','AnimGroupRemove','AliasAdd','AliasRemove'):
            collection=a['groups' if command.startswith('Anim') else 'aliases']
            if command.endswith('Remove'):
                if first in collection:
                    collection.remove(first)
            elif first not in collection:
                collection.append(first)
        elif command in ('RefSet','RefSetFromMsg','RefSetFromRequest','RefClear'):
            self.reference_message(uid,command,args)
        elif command=='SetVisibility':
            a['visible']=first.lower() not in ('0','false','off')
        elif command in ('SetTintColor','SetOpacity','SetScale','ClearTintColor','ClearScale','ClearOpacity'):
            key='tint' if 'Tint' in command else 'opacity' if 'Opacity' in command else 'scale'
            clear=command.startswith('Clear') or not args
            values=[1.] if clear else [number(t) for t in first.split(',')]
            if key=='tint' and max(values)>1:
                values=[v/255 for v in values]
            if len(values) not in (1,3,4):
                raise ValueError('Actor vector')
            value=values[0] if key=='opacity' else (values*3)[:3]
            delay=first if clear else args[1] if len(args)>1 else ''
            duration=round(1000*number(delay)) if re.fullmatch(r'\d+(?:\.\d+)?',delay) else 0
            self.transition(a,key,value,duration)
        else:
            self.engine_message(uid,command,args,props)

    def dispatch(self,uid,event,props):
        if not self.world or not self.world.options.get('replay_chain'):
            return self._dispatch(uid,event,props)
        parent=self.event_id
        self.event_count+=1
        self.event_id=self.event_count
        if self.event_count>2048:
            raise SC2Error('actor_budget','Actor chain step limit')
        try:
            self._dispatch(uid,event,{**props,'_cause':props.get('_cause',parent)})
        finally:
            self.event_id=parent

    def _dispatch(self,uid,event,props):
        a=self.actors[uid]
        if event=='SoundDone' and 'sound_token' in props:
            if a.get('sound_token')!=props['sound_token']:
                return
            self.world.stop(uid)
        if event=='TimerExpired' and 'token' in props:
            key=props['TimerName']
            if a['timers'].get(key)!=props['token']:
                return
            del a['timers'][key]
        if event=='ActorCreation':
            if a['alive']:
                return
            a['alive']=True
        if a.get('destroyed') and event!='ActorCreation':
            return
        if 'position' in props:
            a['position']=props['position'][:]
        chain=self.world and self.world.options.get('replay_chain')
        auto=chain and self.world.options.get('auto_context')
        observed=auto and self.world.options.get('observed_only')
        if auto:
            if observed:
                from .graph_observations import apply_observation
                apply_observation(self.world,uid,event,props)
            from .graph_field_context import prepare,restore,sender,note
            prepare(self.world,uid,event,props)
            if not observed and '_sender' not in props:
                origin=sender(self.world,uid,event)
                if origin:
                    props['_sender']=origin
        if chain:
            from .graph_runtime import update
            update(self.world,a,event,props)
        if self.world:
            self.world.prepare(uid,props)
            if auto and event.startswith('AbilMorph.') and self.world.options.get('preview_defaults'):
                fields=props.setdefault('unit_fields',{})
                if 'Height' not in fields:
                    target=props.get('MorphTo')
                    height=self.world.catalog.unit(target).get('Height') if target in self.world.catalog.units else None
                    fields['Height']=height if height is not None else 0.
                    note(self.world,uid,'Height',fields['Height'],'morph_unit' if height is not None else 'preview_ground')
        if event=='ActorCreation':
            a['destroyed']=False
            a['creator']=props.get('_sender')
            if self.world:
                self.world.created(uid)
                if self.world.inference and a['class']=='CActorQuad':
                    self.world.inference.quad(uid)
        if self.world and self.world.inference:
            from .graph_sound_scene import activate
            if auto and event=='PhysicsImpact' and 'contact' in props:
                from .graph_sound_scene import impact_sound
                impact_sound(self.world,uid,props['contact'])
            elif chain and event=='SoundPayload':
                activate(self.world,uid,props['sound_slot'],props.get('sound_index','None'),props.get('sound_link'),required=True)
            elif event.split('.')[0]=='ModelEvent' and 'ModelEventName' in props:
                activate(self.world,uid,'EventDataSound',props['ModelEventName'])
            elif event.split('.')[0]=='UnitDeath':
                for slot in ('DeathActorSound','DeathActorVoice'):
                    activate(self.world,uid,slot,props.get('sound_index','Normal'))
            elif event=='ActorCreation' and a['class'] in ('CActorAction','CActorSquib'):
                slot='LaunchSound' if a['class']=='CActorAction' else 'HarnessSound'
                activate(self.world,uid,slot,props.get('sound_index','None'))
        if event=='ActorDestruction' and not a['alive']:
            return
        if event.split('.')[0]=='AnimDone':
            key=props.get('AnimName')
            if 'token' in props and a['anims'].get(key,{}).get('token')!=props['token']:
                return
            a['anims'].pop(key,None)
            bracket=a['brackets'].get(key)
            if bracket and len(bracket)>1:
                self.play(uid,key,bracket[1],True)
        self.origin=uid
        self.sender=props.get('_sender')
        messages=[]
        for rule in self.rules[uid]:
            pattern,*tests=[t.strip() for t in rule.get('Terms').split(';')]
            if self.world and self.world.inference and a.get('unit'):
                pattern=pattern.replace('##unitName##',a['unit'])
            if not matches(pattern,event):
                continue
            if auto:
                from .graph_observations import dependencies
                dependencies(self.world,uid,rule,tests,'')
            try:
                if not all(self.condition(uid,test,props) for test in tests):
                    continue
            except (ValueError,OverflowError):
                self.defer(uid,'invalid_condition',tests)
                continue
            target=rule.get('Target','')
            dst=self.target(uid,target)
            if observed:
                from .graph_observations import receiver
                handled,selected=receiver(self,uid,target)
                if handled:
                    dst=selected
            if chain and not observed and uid==self.root and target in ('_Unit','_Selectable') and dst not in (None,uid):
                if self.actors[dst]['class']=='CActorUnit' and 'Target' not in self.roles:
                    self.world.inference.participant('Target','live alias '+target)
            command=rule.get('Send','')
            if auto:
                dependencies(self.world,uid,rule,(),command)
            if chain and a.get('unit'):
                command=command.replace('##unitName##',a['unit'])
            if not observed and self.world and self.world.inference and (chain or event=='ActorCreation' or event.startswith('Signal.')):
                if dst is None:
                    if not chain or command.split()[:1]!=['Destroy']:
                        if auto and target=='_GuideQuadSegment' and a['class']=='CActorQuad':
                            self.world.inference.quad(uid)
                            for child,v in list(self.actors.items()):
                                if v['parent']==uid and target in v['aliases'] and not v['alive'] and not v.get('destroyed'):
                                    self.dispatch(child,'ActorCreation',{'_sender':uid})
                            self.origin,self.sender=uid,props.get('_sender')
                        self.world.inference.resolve(uid,target,command)
                        if auto and self.target(uid,target) is None:
                            restore(self.world,uid,target,event,command,props)
                    dst=self.target(uid,target)
                if dst is not None:
                    self.world.inference.before(uid,command)
            if dst is None and self.world and self.world.inference and command.startswith('Signal '):
                self.world.inference.signal_gap(uid,target,command)
            if self.world and self.world.inference and command.split()[:1]==['Destroy']:
                inference=self.world.inference
                group=inference.cleanup(uid,target) if event=='ActorDestruction' else None
                if auto and dst is None and target.startswith(('::global.','::scope.')):
                    prior=self.ref_store(uid,target).get(target,self.links.get(target))
                    if prior in self.actors and self.actors[prior].get('destroyed'):
                        group=('already_destroyed',[])
                if (event=='ActorCreation' and dst is None and target in self.defs
                        and target not in self.links and not inference.existing(target)):
                    if not observed and uid==self.root and not a.get('owner_checked'):
                        a['owner_checked']=True
                        owner=inference.participant('Owner','death model owner')
                        if owner is not None:
                            a['death_owner']=owner
                    group=('no_prior_instance',[])
                if (chain and group is None and dst is None and target.startswith(('::global.','::scope.'))
                        and target not in self.links and target not in self.ref_store(uid,target)):
                    group=('unbound_reference',[])
                    if auto:
                        writers=sorted(inference.index()[0][target])
                        inference.log.append(dict(reason='cleanup reference',target=target,rule=source_key(rule),
                                                  writers=writers[:32],actor=uid,ms=self.clock,
                                                  status='not_registered' if writers else 'no_creation_writer'))
                if (chain and dst is None and group is None and target
                        and (target in self.defs or target in inference.index()[1])
                        and not inference.existing(target) and target not in self.links):
                    group=('no_prior_instance',[])
                if group is not None:
                    status,receivers=group
                    for receiver in receivers:
                        self.send(receiver,command,props)
                    inference.log.append(dict(reason='cleanup',status=status,receivers=receivers,
                                              target=target,ms=self.clock,actor=uid))
                    messages.append(dict(target=target,send=command,rule=source_key(rule),
                                         applied=bool(receivers),cleanup=status,receivers=receivers))
                    continue
            if (chain and dst is None and target=='_GuideQuadSegment' and a['class']=='CActorQuad'
                    and target not in self.links and command.startswith('SetTintColor ')):
                members=[i for i,v in self.actors.items() if v['alive'] and v['parent']==uid
                         and target in v['aliases']]
                if members:
                    for member in members:
                        before=self.deferred_count
                        try:
                            self.send(member,command,props)
                        except (ValueError,IndexError,OverflowError):
                            self.defer(uid,'invalid_message',command)
                        messages.append(dict(target=member,send=command,rule=source_key(rule),
                                             applied=self.deferred_count==before))
                    continue
            if (auto and dst is None and command.split()[:1]==['Signal']
                    and target not in self.links and not self.world.inference.existing(target)
                    and ((target=='_BodySquib' and command=='Signal Terminate')
                         or (command.startswith('Signal Destroy') and target in self.defs))):
                messages.append(dict(target=target,send=command,rule=source_key(rule),
                                     applied=False,cleanup='no_attached_instance',receivers=[]))
                continue
            if dst is None or not command:
                self.defer(uid,'unresolved_target_or_action',dict(target=rule.get('Target'),send=command))
                continue
            try:
                before=self.deferred_count
                self.send(dst,command,props)
            except (ValueError,IndexError,OverflowError):
                self.defer(uid,'invalid_message',command)
                continue
            messages.append(dict(target=dst,send=command,rule=source_key(rule),
                                 applied=self.deferred_count==before))
        if event=='ActorDestruction':
            a['alive']=False
            a['destroyed']=True
            if self.world:
                self.world.stop(uid)
            a['timers'].clear()
            a['anims'].clear()
            a['brackets'].clear()
            a['transitions'].clear()
            a['refs'].clear()
            for store in (self.globals,self.scope_refs):
                for ref,dst in list(store.items()):
                    if dst==uid:
                        del store[ref]
            for k,child in self.actors.items():
                if child['alive'] and child['parent']==uid:
                    self.post(k,'ActorDestruction')
        self.trace.append(dict(ms=self.clock,actor=uid,event=event,messages=messages,
                               model=a['model'],texture=a['texture'],alive=a['alive']))

        if chain:
            self.trace[-1].update(event_id=self.event_id,cause=props['_cause'],sender=props.get('_sender'))

    def run(self,events,until):
        if not isinstance(events,list) or len(events)>256 or not 0<=until<=600000:
            raise SC2Error('invalid_actor','Expected up to 256 events and 0–600000 ms')
        if self.world and self.world.inference and not self.world.options.get('observed_only'):
            self.world.inference.prelude(events)
        for event in events:
            if not isinstance(event,dict) or not isinstance(event.get('event'),str):
                raise SC2Error('invalid_actor','Expected event records')
            at=event.get('ms',0)
            if not isinstance(at,int) or not 0<=at<=600000 or not isinstance(event.get('facts',{}),dict):
                raise SC2Error('invalid_actor','Invalid timestamp or facts')
            props={k:v for k,v in event.items() if k in ('facts','AnimName','TimerName','ModelEventName','AnimBracketExitReason')}
            if not all(isinstance(v,str) for k,v in props.items() if k!='facts') or not all(
                    isinstance(v,bool) for v in props.get('facts',{}).values()):
                raise SC2Error('invalid_actor','Invalid event properties')
            for field in ('roll','WeaponTargetDistance'):
                if field in event:
                    v=event[field]
                    if type(v) not in (int,float) or not 0<=v<(100 if field=='roll' else 1e9):
                        raise SC2Error('invalid_actor','Invalid chance roll or distance')
                    props[field]=v
            for field in STRINGS:
                if field in event:
                    if not isinstance(event[field],str):
                        raise SC2Error('invalid_actor','Expected event strings')
                    props[field]=event[field]
            if 'observation' in event:
                if not self.world or not self.world.options.get('observed_only'):
                    raise SC2Error('invalid_actor','observation requires observed_only')
                props['observation']=event['observation']
            if 'contact' in event:
                if event['event']!='PhysicsImpact' or not self.world or not self.world.options.get('auto_context'):
                    raise SC2Error('invalid_actor','contact requires PhysicsImpact with auto_context')
                props['contact']=event['contact']
            if event['event']=='SoundPayload':
                if not self.world or not self.world.options.get('replay_chain'):
                    raise SC2Error('invalid_actor','SoundPayload requires world.replay_chain')
                for field in ('sound_slot','sound_link'):
                    if field=='sound_link' and field not in event:
                        continue
                    if not isinstance(event.get(field),str) or not event[field]:
                        raise SC2Error('invalid_actor','Expected a sound slot or link ID')
                    props[field]=event[field]
            if 'sound_index' in event:
                if not isinstance(event['sound_index'],str):
                    raise SC2Error('invalid_actor','Expected sound variant')
                props['sound_index']=event['sound_index']
            if 'position' in event:
                pos=event['position']
                if (not isinstance(pos,list) or len(pos)!=3 or
                        not all(type(v) in (float,int) and abs(v)<1e6 for v in pos)):
                    raise SC2Error('invalid_actor','Expected three coordinates')
                props['position']=pos
            if 'impulse' in event:
                impulse=event['impulse']
                if (not self.world or not isinstance(impulse,dict) or not isinstance(impulse.get('body'),str)
                        or not isinstance(impulse.get('vector'),list) or len(impulse['vector'])!=3
                        or any(type(v) not in (int,float) or not abs(v)<=10000 for v in impulse['vector'])):
                    raise SC2Error('invalid_actor','Expected body and three impulse components')
                props['impulse']=impulse
            fields=event.get('unit_fields',{})
            if not isinstance(fields,dict) or any(type(v) not in (float,int) or not abs(v)<1e12
                                                  for v in fields.values()):
                raise SC2Error('invalid_actor','Expected finite numeric unit fields')
            props['facts']=dict(props.get('facts',{}))
            props['unit_fields']=fields
            for field in MAPS:
                test=event.get(field,{})
                if not isinstance(test,dict) or not all(isinstance(v,bool) for v in test.values()):
                    raise SC2Error('invalid_actor','Expected predicate map')
                props[field]=dict(test)
            responses=event.get('query_results',{})
            if not isinstance(responses,dict) or not all(isinstance(v,list) and len(v)<=64 and
                    all(isinstance(n,str) for n in v) for v in responses.values()):
                raise SC2Error('invalid_actor','Invalid query results')
            props['query_results']=responses
            label=event.get('instance','self')
            if not isinstance(label,str) or label not in self.labels:
                raise SC2Error('invalid_actor','Unknown event receiver')
            if 'subject' in event:
                if not isinstance(event['subject'],str) or event['subject'] not in self.labels:
                    raise SC2Error('invalid_actor','Unknown event subject')
                props['subject']=self.labels[event['subject']]
            if 'sender' in event:
                if not isinstance(event['sender'],str) or event['sender'] not in self.labels:
                    raise SC2Error('invalid_actor','Unknown event sender')
                props['_sender']=self.labels[event['sender']]
            self.post(self.labels[label],event['event'],at,props)
        while True:
            if not self.queue or self.queue[0][0]>until:
                self.tick(until)
                if self.world:
                    self.world.refresh()
                if not self.queue or self.queue[0][0]>until:
                    break
            self.steps+=1
            if self.steps>2048:
                raise SC2Error('actor_budget','Event cycle or step limit')
            ms,_,uid,name,props=heappop(self.queue)
            self.tick(ms)
            self.dispatch(uid,name,props)
            if self.world:
                self.world.refresh()
        return dict(state=self.actors[self.root],world=self.world.result() if self.world else None,labels=self.labels,global_refs=self.globals,
                    scope_refs=self.scope_refs,engine_commands=self.engine,instances=self.actors,trace=self.trace,
                    external=self.external,deferred_count=self.deferred_count,pending=len(self.queue),elapsed_ms=until)


def replay(root,name,request,resolve=None,dependencies=(),install=None):
    if not isinstance(request,dict):
        raise SC2Error('invalid_actor','Expected an Actor timeline object')
    allowed={'events','until_ms','facts','durations','trace_only','scope','world'}
    if set(request)-allowed:
        raise SC2Error('invalid_actor','Unknown timeline option')
    facts=request.get('facts',{})
    durations=request.get('durations',{})
    until=request.get('until_ms',0)
    if (not isinstance(facts,dict) or not all(isinstance(v,bool) for v in facts.values())
            or not isinstance(until,int) or not isinstance(durations,dict)
            or any(not isinstance(v,dict) or any(not isinstance(t,int) or not 0<t<=600000
                    for t in v.values()) for v in durations.values())):
        raise SC2Error('invalid_actor','Invalid timeline facts, durations or end time')
    events=request.get('events',[{'event':'ActorCreation'}])
    class Timings(dict):
        def get(self,key,default=None):
            if key not in self and resolve and len(self)<32:
                self[key]=resolve(key)
            return super().get(key,default)
    definitions=catalog(root,dependencies)
    scene=None
    if 'world' in request:
        from .graph_world import SceneCatalog, World
        options=request['world']
        if not isinstance(options,dict):
            raise SC2Error('invalid_actor','Expected a world object')
        if options.get('starcoop_reference') is True or 'reference_ids' in options:
            if options.get('starcoop_reference') is True and 'reference_ids' in options:
                raise SC2Error('invalid_actor','Choose either reference_ids or starcoop_reference')
            from .graph_store import native_reader
            if install is None:
                raise SC2Error('actor_catalog_unavailable','Missing game installation')
            with native_reader(install) as reader:
                if 'reference_ids' in options:
                    scene=SceneCatalog(root,dependencies)
                    scene.select_references(reader,definitions,options['reference_ids'])
                else:
                    scene=SceneCatalog(root,dependencies,reader)
            definitions={**scene.references,**definitions}
        else:
            scene=SceneCatalog(root,dependencies)
    machine=Machine(definitions,name,facts=facts,durations=Timings(durations))
    if isinstance(events,list) and any(isinstance(e,dict) and 'unit_fields' in e for e in events):
        machine.validators=field_validators(root,dependencies)
    machine.attach(request.get('scope',{}))
    if scene:
        World(machine,scene,options)
    return machine.run(events,until)


def composite(image,state):
    from PIL import Image
    scale=state['scale']
    width,height=image.size
    w,h=[max(1,round(n*min(abs(s),3.))) for n,s in zip((width,height),scale)]
    tint=state['tint']
    if tint!=[1.,1.,1.]:
        image=image.point([min(255,max(0,round(x*c))) for c in tint for x in range(256)])
    if (w,h)!=(width,height):
        image=image.resize((w,h),Image.Resampling.LANCZOS)
        frame=Image.new('RGB',(width,height),(18,23,34))
        frame.paste(image,((width-w)//2,(height-h)//2))
        image=frame
    opacity=min(1.,max(0.,state['opacity']))
    return Image.blend(Image.new('RGB',image.size,(18,23,34)),image,opacity) if opacity<1. else image
