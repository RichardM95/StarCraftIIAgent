"""Actor scope and external bindings. Definitions and live instances are distinct."""
from .errors import SC2Error


STRINGS=('At','MorphTo','MorphFrom','ModelVariation','WeaponTargetElevation','KilledByEffect',
         'Taunt','Scope','OverkillType','Level','EffectExecuteIndex','AbilKey')
MAPS=('ValidateUnit','ValidatePlayer','ValidateEffect','Option','FlyerHelper','ScopeContains',
      'IsLocalParticipantType')


def invalid(message):
    raise SC2Error('invalid_actor',message)


def string_map(data):
    return isinstance(data,dict) and all(isinstance(k,str) and isinstance(v,str) for k,v in data.items())


class Scope:
    def init_scope(self):
        self.labels={'self':'0'}
        self.links={}
        self.roles={}
        self.requests={}
        self.globals={}
        self.scope_refs={}
        self.engine=[]
        self.sender=None
        self.validators={}

    def attach(self,scene):
        if not isinstance(scene,dict) or set(scene)-{'instances','bindings','requests','initial','roles'}:
            invalid('Expected instances, bindings, requests or initial')
        instances=scene.get('instances',{})
        if not isinstance(instances,dict) or len(instances)>64:
            invalid('Expected up to 64 external instances')
        for label,name in instances.items():
            if (not isinstance(label,str) or not label or label.isdigit() or label=='self'
                    or not isinstance(name,str) or name not in self.defs):
                invalid('Invalid external Actor label or definition')
            dst=self.spawn(name,None)
            self.actors[dst]['alive']=True
            self.labels[label]=dst
        for field,target in [('bindings',self.links),('requests',self.requests),('roles',self.roles)]:
            entries=scene.get(field,{})
            if not string_map(entries) or not all(s in self.labels for s in entries.values()):
                invalid('Unknown external Actor binding')
            target.update({k:self.labels[s] for k,s in entries.items()})
        initial=scene.get('initial',{})
        if not isinstance(initial,dict):
            invalid('Invalid initial Actor state')
        for label,item in initial.items():
            if label not in self.labels or not isinstance(item,dict) or set(item)-{'alive','status','animations','position','rotation','target_visible','game_radius','variation','parent'}:
                invalid('Invalid initial Actor state')
            uid=self.labels[label]
            a=self.actors[uid]
            if 'parent' in item:
                parent=item['parent']
                if not isinstance(parent,str) or parent not in self.labels or label==parent:
                    invalid('Unknown or cyclic scene parent')
                dst=self.labels[parent]
                ancestor=dst
                while ancestor is not None:
                    if ancestor==uid:
                        invalid('Cyclic scene parent')
                    ancestor=self.actors[ancestor]['parent']
                a['parent']=dst
            if 'target_visible' in item:
                if not isinstance(item['target_visible'],bool):
                    invalid('Expected target visibility')
                a['target_visible']=item['target_visible']
            if 'variation' in item:
                if not isinstance(item['variation'],str):
                    invalid('Expected a model variation string')
                a['variation']=item['variation']
            if 'game_radius' in item:
                if type(item['game_radius']) not in (int,float) or not 0<=item['game_radius']<1e6:
                    invalid('Expected a nonnegative game radius')
                a['game_radius']=item['game_radius']
            if 'alive' in item:
                if not isinstance(item['alive'],bool):
                    invalid('Expected boolean alive')
                a['alive']=item['alive']
            status=item.get('status',{})
            if not isinstance(status,dict) or not all(isinstance(v,int) for v in status.values()):
                invalid('Expected integer statuses')
            a['status'].update(status)
            anims=item.get('animations',{})
            if not string_map(anims):
                invalid('Expected animation names and clips')
            for k,v in anims.items():
                self.play(uid,k,v,True)
            for k in ('position','rotation'):
                if k in item:
                    values=item[k]
                    if not isinstance(values,list) or len(values)!=3 or not all(isinstance(v,(float,int)) and abs(v)<1e6 for v in values):
                        invalid('Expected three finite coordinates')
                    a[k]=list(values)

    def ref_store(self,uid,key):
        if key.startswith('::global.'):
            return self.globals
        if key.startswith('::scope.'):
            return self.scope_refs
        return self.actors[uid]['refs']

    def target(self,uid,key,seen=()):
        if key in ('','_Self','::Self'):
            return uid
        if key in seen or len(seen)>=16:
            return None
        a=self.actors[uid]
        ref=self.ref_store(uid,key).get(key)
        if ref is False:
            return None
        if ref is not None:
            return self.target(uid,ref,seen+(key,))
        dst=self.links.get(key)
        if dst is None:
            if key=='::Sender':
                dst=self.sender
            elif key=='::Creator':
                dst=a['parent'] or a.get('creator')
            elif key in ('_Host','::Host','::Supporter'):
                spec=a.get('subjects',{}).get('::Supporter' if key=='::Supporter' else '::Host')
                if spec:
                    subject=spec['Subject']
                    role=spec.get('Scope')
                    if role and role in self.roles:
                        candidate=self.roles[role]
                        v=self.actors[candidate]
                        if v['id']==subject or subject in v['aliases']:
                            dst=candidate
                    elif subject not in seen:
                        dst=self.target(uid,subject,seen+(key,))
                elif key!='::Supporter':
                    dst=a['parent']
            elif key.startswith('::') and key[2:] in self.roles:
                dst=self.roles[key[2:]]
            elif key=='::Main':
                dst=self.root
            elif key in self.actors:
                dst=key
            else:
                ids=[k for k,v in self.actors.items() if v['alive'] and
                     (v['id']==key or key in v['aliases'])]
                if len(ids)!=1:
                    return None
                dst=ids[0]
        return dst if dst is not None and self.actors[dst]['alive'] else None

    def bind(self,uid,name,dst):
        store=self.ref_store(uid,name)
        if dst is None or not self.actors[dst]['alive']:
            store[name]=False
            self.defer(uid,'missing_reference',name)
        else:
            store[name]=dst

    def reference_message(self,uid,command,args):
        first=args[0]
        if command=='RefClear':
            self.ref_store(uid,first).pop(first,None)
            if first in self.links:
                self.ref_store(uid,first)[first]=False
        elif command=='RefSetFromRequest':
            dst=self.requests.get(' '.join(args[1:]))
            if dst is None and len(args)==2 and self.world and self.world.options.get('replay_chain'):
                matches=[k for k,v in self.actors.items() if v['parent']==uid and v['id']==args[1]
                         and not v.get('destroyed')]
                if len(matches)==1:
                    self.ref_store(uid,first)[first]=matches[0]
                    return
            if dst is None and len(args)>2 and args[-2]=='Find':
                dst=self.requests.get(args[-1])
            if dst is None and len(args)>=4 and args[3]=='Find':
                role=self.roles.get(args[2])
                matches=[k for k,v in self.actors.items() if v['alive'] and
                         (v['id']==args[1] or args[1] in v['aliases']) and
                         (role is None or k==role or v['parent']==role)]
                if len(matches)==1:
                    dst=matches[0]
            if dst is None and len(args)==4 and args[1]=='::Main' and args[3]=='Find':
                dst=self.roles.get(args[2])
            self.bind(uid,first,dst)
        else:
            source=self.origin if command=='RefSet' and self.origin is not None else uid
            if command=='RefSet' and args[1]=='Implicit':
                self.ref_store(uid,first).pop(first,None)
                return
            dst=self.target(source,args[1])
            if dst is None and self.world and self.world.options.get('replay_chain') and not self.world.options.get('observed_only'):
                self.world.inference.resolve(self.root,args[1],command)
                dst=self.target(source,args[1])
            self.bind(uid,first,dst)

    def predicate(self,uid,test,arg,props):
        a=self.actors[uid]
        if test=='PlayerHasReward' and self.world and self.world.inference and not self.world.options.get('observed_only'):
            term=test+' '+arg
            if term not in props.get('facts',{}) and term not in self.facts:
                self.world.inference.log.append(dict(reason='no player rewards',reward=arg,assumed=False))
                return False
        if test=='ScopeContains':
            if any(b['alive'] and (arg==b['id'] or arg in b['aliases']) for b in self.actors.values()):
                return True
            return self.target(uid,arg) is not None or props.get(test,{}).get(arg,False)
        if test=='RefExists':
            return self.target(uid,arg) is not None
        if test=='PassChance':
            threshold=float(arg)
            if threshold>=100 or threshold<=0:
                return threshold>=100
            if 'roll' in props:
                return props['roll']<threshold
            if self.world and self.world.inference and not self.world.options.get('observed_only') and test+' '+arg not in props.get('facts',{}) and test+' '+arg not in self.facts:
                return self.world.chance(uid,threshold)
        if test=='WeaponTargetDistance' and test in props:
            op,threshold=arg.split()
            d=props[test]-float(threshold)
            return {'LE':d<=0,'LT':d<0,'GE':d>=0,'GT':d>0,'EQ':d==0,'NE':d!=0}.get(op)
        if test=='ModelVariation' and test not in props and 'variation' in a:
            return a['variation']==arg
        if test in STRINGS:
            if test in props:
                if test=='KilledByEffect' and arg.startswith('{'):
                    return props[test]==arg or props[test] in arg.strip('{}').split()
                if test=='WeaponTargetElevation' and props[test]!=arg:
                    op,limit=arg.split()
                    d=float(props[test])-float(limit)
                    return {'LE':d<=0,'LT':d<0,'GE':d>=0,'GT':d>0,'EQ':d==0,'NE':d!=0}.get(op)
                return props[test]==arg
        if test=='AnimPlaying':
            return arg in a['anims'] or any(x['clip']==arg for x in a['anims'].values())
        if test in MAPS:
            if arg in props.get(test,{}):
                return props[test][arg]
        if self.world and test in ('ValidateUnit','ValidatePlayer'):
            subject=a
            if test=='ValidateUnit' and self.world.options.get('observed_only') and a['class']!='CActorUnit':
                candidate=self.actors.get(props.get('subject',a.get('subject',self.roles.get('Target'))))
                if candidate and candidate['alive'] and candidate['class']=='CActorUnit':
                    subject=candidate
            result=self.world.check(test,arg,subject)
            if result is not None:
                return result
        if test=='ValidateUnit' and arg in self.validators:
            field,op,value=self.validators[arg]
            fields=props.get('unit_fields',{})
            if field in fields:
                d=fields[field]-value
                return {'LE':d<=0,'LT':d<0,'GE':d>=0,'GT':d>0,'EQ':d==0,'NE':d!=0}.get(op)
        return None

    def engine_message(self,uid,command,args,props):
        """Apply local state and capture commands that need a scene executor."""
        a=self.actors[uid]
        first=args[0] if args else ''
        state=a['properties']
        if command in ('SetBearingsFrom','SetRotationFrom','LookAtEngage'):
            src=self.target(uid,first or '::Supporter')
            if src is None:
                self.defer(uid,'missing_bearings_source',first)
                return
            if command=='LookAtEngage':
                state['look_at']=src
            else:
                axes=('position','rotation') if command=='SetBearingsFrom' else ('rotation',)
                for axis in axes:
                    if axis not in self.actors[src]:
                        self.defer(uid,'missing_transform',axis)
                        return
                a.update({axis:list(self.actors[src][axis]) for axis in axes})
        elif command in ('TextureSelectByMatch','TextureSelectBySlot'):
            state.setdefault('texture_selections',{})[first]=dict(command=command,arguments=args[1:])
        elif command=='SetLocalTintColor':
            from .graph_events import number
            color=[number(v)/255 for v in first.split(',')]
            if len(color)!=3:
                raise ValueError('local tint')
            state['local_tint']=color
            a['tint']=color
        elif command=='Attach':
            host=self.target(uid,first)
            if host is None:
                self.defer(uid,'missing_attachment_host',args)
                return
            state['attachment']=dict(host=host,site=args[1:])
        elif command=='LookAtDisengage':
            state.pop('look_at',None)
        elif command=='HostSiteOpsSet':
            state['host_site_ops']=args
        elif command in ('AnimHookSet','AnimHookClear'):
            hooks=state.setdefault('animation_hooks',{})
            if command=='AnimHookSet':
                hooks[first]=args[1:]
            else:
                hooks.pop(first,None)
        elif command in ('AnimBaselineStart','AnimBaselineStop'):
            state['baseline']=command.endswith('Start')
        elif command in ('ModelSuddenMotionStart','ModelSuddenMotionStop'):
            state['sudden_motion']=command.endswith('Start')
        elif command.startswith('ModelMaterial'):
            target=uid
            if command.endswith(('To','From')):
                target=self.target(uid,first)
                if target is None:
                    self.defer(uid,'missing_material_target',first)
                    return
                material=a['id']
            else:
                material=first
            materials=self.actors[target]['properties'].setdefault('materials',[])
            if 'Remove' in command:
                if material in materials:
                    materials.remove(material)
            elif material not in materials:
                materials.append(material)
        elif command in ('TerrainSquibActivateGroup','TerrainSquibDeactivate'):
            state['terrain_squib']=first if command.endswith('Group') else None
        elif command in ('CreepEngulfmentStartTransition','CreepEngulfmentStopTransition'):
            state['creep_transition']='Start' in command
        elif command in ('PhysicsImpactsEnable','PhysicsTerminate','DeathCustomsEnablePhysics'):
            state['physics_enabled']=command!='PhysicsTerminate' and first!='0'
        elif command in ('ForceSetRadius','ForceSetMagnitude','AnimBlendTimeApply','SetWalkAnimMoveSpeed'):
            from .graph_events import number
            if command=='AnimBlendTimeApply' and not args:
                state[command]=True
            else:
                state[command]=number(first)
                if self.world and command.startswith('ForceSet'):
                    self.world.force(uid,command,args)
        elif command=='SetTeamColor':
            state['team_color']=first
        elif command=='SetTintColorBlendPair':
            from .graph_events import number
            colors=[[number(v)/255 for v in item.split(',')] for item in args[:2]]
            if len(colors)!=2 or any(len(c)!=3 for c in colors):
                raise ValueError('color pair')
            a['tint']=colors[0]
            self.transition(a,'tint',colors[1],round(number(args[2])*1000))
        elif command=='Transition':
            from .graph_events import number
            self.transition(a,'opacity',0. if first=='Out' else 1.,round(number(args[1])*1000))
        elif command=='AttachSetRotationFrom':
            state.setdefault('attachment_rotations',{})[first]=args[1:]
        elif command=='QueryPersistent':
            state.setdefault('persistent_queries',[]).append(args)
            if self.world:
                self.world.watch(uid,args)
        elif command in ('QueryRegion','QueryRadius'):
            response=props.get('query_results',{}).get(' '.join(args))
            if response is None and self.world and self.world.query(uid,command,args):
                response=[]
            if response is None:
                self.defer(uid,'query_requires_world',args)
                return
            for name in response:
                self.post(uid,name)
        elif command in ('PreTargetingUpdate','SetFilter','SetStatusBarOn','SetTransferOverrideAnim',
                         'SetSoundSuffix','SoundSetVolume','SoundSetPitch','HideWorkerCount',
                         'DeathCustomize'):
            state[command]=args
        elif command in ('ActionImpact','ActionDamage','ActionDamagePhysics','ActionImpactPhysics','PlayUnitSound'):
            state[command]=state.get(command,0)+1
            if self.world and self.world.inference and command in ('ActionImpact','ActionDamage'):
                from .graph_sound_scene import activate
                activate(self.world,uid,command[6:]+'Sound',props.get('sound_index','None'))
            if self.world and command.endswith('Physics'):
                self.world.impulse(uid,command,props)
        else:
            self.defer(uid,'unknown_engine_message',command)
            return
        if self.world and command in ('SoundSetVolume','SoundSetPitch','PlayUnitSound'):
            self.world.sound(uid,command,args)
        self.engine.append(dict(ms=self.clock,actor=uid,command=command,args=args))
