"""Emitter tests for the exact NativeLib player-group loop; no native pass claim."""
import re
from xml.etree import ElementTree as E
import pytest
from sc2_mcp.errors import SC2Error
from test_trigger_codegen_stop_looping import Tree

TEMPLATE = '''#AUTOVAR(g, playergroup) = #PARAM(group);
#AUTOVAR(var) = -1;
while (true) {
    #AUTOVAR(var) = PlayerGroupNextPlayer(#AUTOVAR(g), #AUTOVAR(var));
    if (#AUTOVAR(var) < 0) { break; }
    #SUBFUNCS(actions)
}'''

class PlayerTree(Tree):
    def __init__(self):
        super().__init__()
        self.generator.bindings=type('B',(),{
            'used':[], 'aliases':{},
            'type':lambda s,e,d,k,tag:e.find(tag+'/Type').get('Value') if e.find(tag+'/Type') is not None else 'void' if tag=='ReturnType' else None,
            'raw_type':lambda s,e,d,k,tag:e.find(tag+'/Type').get('Value') if e.find(tag+'/Type') is not None else 'void' if tag=='ReturnType' else None,
            'candidates':lambda s,n:[],
            'bind':lambda s,*a:a[0]+'('+', '.join(a[3])+')'+(';' if a[4] else ''),
        })()
        self.loop=self.definition('PickEachPlayerInGroup',ident='5084725D')
        f=self.nodes[self.loop];E.SubElement(f,'FlagSubFunctions');E.SubElement(f,'FlagAllowBreak')
        E.SubElement(f,'ScriptCode').text=TEMPLATE
        self.group_slot=self.put('ParamDef','Ntve','42AB3EFD');p=self.nodes[self.group_slot]
        E.SubElement(p,'Identifier').text='group';E.SubElement(E.SubElement(p,'ParameterType'),'Type',Value='playergroup')
        self.ref(f,'Parameter',self.group_slot)
        self.actions=self.put('SubFuncType','Ntve','DEA91B62');s=self.nodes[self.actions]
        E.SubElement(s,'Identifier').text='actions';E.SubElement(s,'Action');self.ref(f,'SubFunctionType',self.actions)
        self.alias=self.put('FunctionDef','Ntve','8570CA61');a=self.nodes[self.alias]
        E.SubElement(a,'Identifier').text='PlayerGroupLoopCurrent';E.SubElement(a,'FlagCall');E.SubElement(a,'FlagOperator')
        E.SubElement(E.SubElement(a,'ReturnType'),'Type',Value='int')
        E.SubElement(a,'ScriptCode').text='#AUTOVAR(var,ancestor:PickEachPlayerInGroup)'

    def variable(self,name,kind='playergroup'):
        k=self.put('Variable');e=self.nodes[k];E.SubElement(e,'Identifier').text=name
        E.SubElement(E.SubElement(e,'VariableType'),'Type',Value=kind);return k

    def script(self,text):
        f=self.definition('Custom');E.SubElement(self.nodes[f],'FlagCustomScript')
        c=self.call(f);E.SubElement(self.nodes[c],'ScriptCode').text=text;return c

    def player_loop(self,group,children=()):
        c=self.call(self.loop,{'actions':children});p=self.put('Param');e=self.nodes[p]
        self.ref(e,'ParameterDef',self.group_slot);self.ref(e,group[1],group);self.ref(self.nodes[c],'Parameter',p);return c

    def probe(self,name='Probe',expr=None,return_type=None):
        f=self.definition(name);e=self.nodes[f];E.SubElement(e,'FlagNative')
        if return_type:E.SubElement(E.SubElement(e,'ReturnType'),'Type',Value=return_type)
        c=self.call(f)
        if expr is not None:
            pd=self.put('ParamDef','Ntve');p=self.nodes[pd];E.SubElement(p,'Identifier').text='player'
            E.SubElement(E.SubElement(p,'ParameterType'),'Type',Value='int');self.ref(e,'Parameter',pd)
            arg=self.put('Param');self.ref(self.nodes[arg],'ParameterDef',pd);self.ref(self.nodes[arg],'FunctionCall',expr)
            self.ref(self.nodes[c],'Parameter',arg)
        return c

    def body_calls(self,*calls):
        k=self.put('FunctionDef');n=self.nodes[k]
        for c in calls:self.ref(n,'FunctionCall',c)
        return self.generator.body(self.doc,k,n)

def temps(out):
    pairs=re.findall(r'(\w+) = PlayerGroupNextPlayer\((\w+), \1\);',out)
    assert pairs
    return pairs

def test_official_shell_hoists_declarations_and_evaluates_group_once():
    t=PlayerTree();out=t.body_calls(t.player_loop(t.probe('GetGroup',return_type='playergroup'),[t.script('Mark();')]))
    cur,grp=temps(out)[0]
    assert out.count('GetGroup()')==1
    assert out.index('playergroup '+grp+';')<out.index(grp+' = GetGroup();')<out.index(cur+' = -1;')<out.index('while (true)')
    assert out.index('int '+cur+';')<out.index(grp+' = GetGroup();')
    assert out.index('if ('+cur+' < 0) { break; }')<out.index('Mark();')

def test_alias_binds_nearest_and_outer_scope_restores_after_inner():
    t=PlayerTree();g=t.variable('Group')
    probe=lambda name:t.probe(name,t.call(t.alias))
    inner=t.player_loop(g,[probe('Inner')]);out=t.body_calls(t.player_loop(g,[probe('OuterBefore'),inner,probe('OuterAfter')]))
    (outer,_),(inside,_)=temps(out)
    assert outer!=inside and 'OuterBefore('+outer+');' in out and 'Inner('+inside+');' in out and 'OuterAfter('+outer+');' in out

def test_inner_group_argument_resolves_outer_alias_before_inner_scope():
    t=PlayerTree();group=t.probe('GroupForPlayer',t.call(t.alias),'playergroup')
    out=t.body_calls(t.player_loop(t.variable('Group'),[t.player_loop(group,[])]))
    (outer,_),(_,inner_group)=temps(out)
    assert inner_group+' = GroupForPlayer('+outer+');' in out

def test_siblings_and_repeated_bodies_do_not_reuse_live_temps_or_leak():
    t=PlayerTree();g=t.variable('Group');a=t.player_loop(g,[]);b=t.player_loop(g,[])
    out=t.body_calls(a,b);pairs=temps(out);assert len(pairs)==2 and len({x for p in pairs for x in p})==4
    assert t.body_calls(a,b)==out
    assert getattr(t.generator,'loop_depth',0)==0

def test_stop_looping_and_error_cleanup():
    t=PlayerTree();g=t.variable('Group');good=t.player_loop(g,[t.call(t.stop)])
    out=t.body_calls(good);assert out.count('break;')==2
    bad=t.player_loop(g,[t.call(t.alias)]) # alias as action is invalid
    with pytest.raises(SC2Error):t.body_calls(bad)
    assert t.generator.loop_depth==0 and not t.generator.stack and not t.generator.call_sites
    assert t.body_calls(good)==out

@pytest.mark.parametrize('corruption',['template','identifier','parameter-type','role','allow-break','shadow'])
def test_mutated_loop_definition_is_rejected(corruption):
    t=PlayerTree();f=t.nodes[t.loop]
    if corruption=='template':f.find('ScriptCode').text='broken'
    elif corruption=='identifier':f.find('Identifier').text+='X'
    elif corruption=='parameter-type':t.nodes[t.group_slot].find('ParameterType/Type').set('Value','int')
    elif corruption=='role':t.nodes[t.actions].find('Identifier').text='body'
    elif corruption=='allow-break':f.remove(f.find('FlagAllowBreak'))
    else:
        replacement=('Other','FunctionDef','5084725D');t.nodes[replacement]=f;t.loop=replacement
    with pytest.raises(SC2Error):t.body_calls(t.player_loop(t.variable('Group'),[]))
    assert getattr(t.generator,'loop_depth',0)==0

def test_alias_outside_loop_and_mutated_alias_rejected():
    t=PlayerTree()
    with pytest.raises(SC2Error):t.body_calls(t.probe(expr=t.call(t.alias)))
    t.nodes[t.alias].find('ScriptCode').text='#AUTOVAR(var)'
    with pytest.raises(SC2Error):t.body_calls(t.player_loop(t.variable('Group'),[t.probe(expr=t.call(t.alias))]))

def test_nested_ordinary_loop_does_not_hide_player_alias():
    t=PlayerTree();body=t.call(t.repeat,{'actions':[t.probe('InsideRepeat',t.call(t.alias)),t.call(t.stop)]})
    out=t.body_calls(t.player_loop(t.variable('Group'),[body]));cursor,_=temps(out)[0]
    assert 'InsideRepeat('+cursor+');' in out and out.count('while (true)')==2

def integer_loop(t,children):
    from test_trigger_codegen_foreach_constant import TEMPLATE as INTEGER_TEMPLATE
    f=t.definition('ForEachInteger',['actions'],ident='66474248');node=t.nodes[f]
    E.SubElement(node,'FlagAllowBreak');E.SubElement(node,'ScriptCode').text=INTEGER_TEMPLATE
    call=t.call(f,{'actions':children})
    for ident,name,value in [('8CB41668','var',None),('F13E2CDE','s','0'),('C25E6187','e','1'),('F3144A4A','increment','1')]:
        slot=t.put('ParamDef','Ntve',ident);p=t.nodes[slot];E.SubElement(p,'Identifier').text=name
        E.SubElement(E.SubElement(p,'ParameterType'),'Type',Value='anyvariable' if value is None else 'int');t.ref(node,'Parameter',slot)
        arg=t.put('Param');p=t.nodes[arg];t.ref(p,'ParameterDef',slot)
        if value is None:t.ref(p,'Variable',t.variable('Index','int'))
        else:E.SubElement(p,'ValueType',Type='int');E.SubElement(p,'Value').text=value
        t.ref(t.nodes[call],'Parameter',arg)
    return call

def test_integer_loop_inside_player_loop_keeps_player_cursor():
    t=PlayerTree();count=integer_loop(t,[t.probe('InsideInt',t.call(t.alias))])
    out=t.body_calls(t.player_loop(t.variable('Group'),[count]));cursor,_=temps(out)[0]
    assert 'InsideInt('+cursor+');' in out and 'gv_Index = 0;' in out

def test_player_loop_inside_integer_loop_initializes_cursor_per_iteration():
    t=PlayerTree();inner=t.player_loop(t.variable('Group'),[])
    out=t.body_calls(integer_loop(t,[inner]));cursor,_=temps(out)[0]
    assert out.index('while (gv_Index')<out.index(cursor+' = -1;')

def test_official_non_executable_metadata_is_accepted():
    t=PlayerTree()
    for f in [t.loop,t.alias]:E.SubElement(t.nodes[f],'Label',Type='Label',Library='Ntve',Id='00000011')
    E.SubElement(t.nodes[t.group_slot],'Default',Type='Param',Library='Ntve',Id='F4D458E8')
    out=t.body_calls(t.player_loop(t.variable('Group'),[t.probe('Meta',t.call(t.alias))]))
    assert 'Meta('+temps(out)[0][0]+');' in out
