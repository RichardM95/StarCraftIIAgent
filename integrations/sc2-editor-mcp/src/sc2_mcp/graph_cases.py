"""Reference cases from reviewed GUI examples and explicit Catalog relations."""
import json
from .agent_bridge import WORKSPACE

GUI = {'初始化':'initialization','任务目标':'objectives','胜负':'victory-defeat','区域':'regions',
       '计时器':'timers','攻击波':'waves','难度':'difficulty','对白':'transmissions',
       '对话':'conversations','界面':'dialogs','镜头':'cinematics'}
# The relation and the target type must both be present. Behavior remains a candidate.
CHAIN = {'范围伤害':('CEffectEnumArea','CEffectDamage'),
         '持续伤害':('CEffectCreatePersistent','CEffectDamage'),
         '连锁效果':('CEffectEnumArea','CEffectEnumArea'),
         '光环':('CEffectEnumArea','CEffectApplyBehavior'),
         '周期召唤':('CEffectCreatePersistent','CEffectCreateUnit')}
TERMS={'复活':('revive','resurrect','rebirth'),'护盾':('shield','barrier'),
       '无敌':('invulnerable','invulnerablebuff','invulnerability'),
       '死亡触发':('death','onkill'),'叠层':('stack','charge'),
       '状态切换':('switch','toggle'),'天赋':('talent',),'按钮替换':('replacebutton','buttonswap'),
       '多阶段Boss':('bossphase','bossstage','bossfight')}


def cases(db,query,limit,offset):
    if query in CHAIN:
        from collections import defaultdict,deque
        src,dst=CHAIN[query]
        queue=deque()
        destinations=defaultdict(list)
        for node,tag,file in db.execute("""select distinct node_id,tag,file from definitions
                where tag in (?,?) and (source_class='reference_export' or file like '%/reference/casc/%')
                order by node_id,file""",(src,dst)):
            if tag==src:
                queue.append(((node,),file))
            if tag==dst:
                destinations[node].append(file)
        links=defaultdict(list)
        for a,b,file in db.execute("""select distinct source,target,source_file from edges
                where type='references_effect' and
                (source_class='reference_export' or source_file like '%/reference/casc/%')
                order by source,target,source_file"""):
            links[a,file].append(b)
        matches=[]
        steps=0
        while queue and steps<50000 and len(matches)<=offset+limit:
            path,file=queue.popleft()
            steps+=1
            for node in links.get((path[-1],file),()):
                if node in path:
                    continue
                if file in destinations.get(node,()):
                    matches.append(dict(start=path[0],node=node,path=[*path,node],depth=len(path),file=file))
                if len(path)<4 and len(queue)<50000:
                    queue.append(((*path,node),file))
        rows=matches[offset:offset+limit+1]
        coverage='bounded_reference_paths'
    elif query in TERMS:
        terms=TERMS[query]
        sql="""select node_id,tag,source_class,file from definitions
               where (source_class='reference_export' or file like '%/reference/casc/%') and (""" + \
            ' or '.join('instr(lower(object_id),?)' for _ in terms)+') order by node_id limit ? offset ?'
        rows=list(map(dict,db.execute(sql,(*terms,limit+1,offset))))
        coverage='name_candidates'
    elif query in GUI or query in GUI.values():
        data=json.loads((WORKSPACE/'wiki/reference/trigger-cases.json').read_text('utf8'))
        rows=[case for case in data['cases'] if case['mechanism']==GUI.get(query,query)][offset:offset+limit+1]
        coverage='curated_gui_reference_only'
    else:
        return None
    return dict(items=rows[:limit],truncated=len(rows)>limit,coverage=coverage,
                behavior_verified=False,active_dependency_verified=False)
