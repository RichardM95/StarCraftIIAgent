"""Native counted Repeat: source-bound emitter/semantic checks, not game acceptance."""
import re
from types import SimpleNamespace
import xml.etree.ElementTree as E
import pytest
from sc2_mcp.errors import SC2Error
from sc2_mcp.galaxy_frontend import check_files
from test_trigger_codegen_stop_looping import Tree
from test_trigger_codegen_foreach_dynamic import script,variable,replace_arg

TEMPLATE='#INITAUTOVAR(n,count)for(#AUTOVAR(i)=1;#AUTOVAR(i)<=#AUTOVAR(n);#AUTOVAR(i)+=1){#SUBFUNCS(actions)}'

def repeat_tree(count='3',breaking=False):
    t=Tree();t.doc.name=lambda key:key[2];t.doc.sha256='fixture'
    def type_of(e,d,k,tag):
        child=e.find(tag+'/Type');return child.get('Value') if child is not None else None
    t.generator.bindings=SimpleNamespace(type=type_of,raw_type=type_of,used=[])
    definition=('Ntve','FunctionDef','00000349');slot=('Ntve','ParamDef','00000677');role=('Ntve','SubFuncType','00000008')
    nodes={definition:'<Element Type="FunctionDef" Id="00000349"><Identifier>Repeat</Identifier><Label Type="Label" Library="Ntve" Id="00000002"/><FlagAction/><FlagSubFunctions/><FlagAllowBreak/><Parameter Type="ParamDef" Library="Ntve" Id="00000677"/><SubFunctionType Type="SubFuncType" Library="Ntve" Id="00000008"/><ScriptCode>'+TEMPLATE.replace('<','&lt;')+'</ScriptCode></Element>',
           slot:'<Element Type="ParamDef" Id="00000677"><Identifier>count</Identifier><ParameterType><Type Value="int"/></ParameterType><Default Type="Param" Library="Ntve" Id="00000551"/><Limits Value="1,N"/></Element>',
           role:'<Element Type="SubFuncType" Id="00000008"><Identifier>actions</Identifier><Action/></Element>'}
    for key,xml in nodes.items():t.nodes[key]=E.fromstring(xml)
    key=add_repeat(t,count,[t.call(t.stop)] if breaking else [script(t,'gv_Hits = gv_Hits + 1;')])
    return t,key,t.nodes[definition]

def add_repeat(t,count,actions):
    key=t.call(('Ntve','FunctionDef','00000349'),{'actions':actions});p=t.put('Param');node=t.nodes[p]
    t.ref(node,'ParameterDef',('Ntve','ParamDef','00000677'))
    E.SubElement(node,'ValueType',Type='int');E.SubElement(node,'Value').text=str(count)
    t.ref(t.nodes[key],'Parameter',p);return key

def frontend(body):
    result=check_files({'test.galaxy':'int gv_Hits;\nint gv_Limit;\nnative int ProbeCount();\nvoid Check() {\n'+body+'\n}\n'},'test.galaxy')
    assert result['status']=='static validation passed',result

@pytest.mark.parametrize('count',[-2,0,1,3,13])
def test_exact_native_repeat_declaration_and_iteration_bounds(count):
    t,key,_=repeat_tree(str(count));out=t.body(key);frontend(out)
    cache=re.search(r'(\w+) = '+re.escape(str(count))+r';',out).group(1)
    condition=re.search(r'while\s*\(\s*(\w+)\s*<=\s*'+cache+r'\s*\)',out);assert condition,out
    index=condition.group(1)
    assert index!=cache
    assert re.search(r'\b'+index+r' = 1;',out)
    assert re.search(r'\b'+index+r' = '+index+r' \+ 1;',out)
    assert out.index('int '+cache+';')<out.index(cache+' = '+str(count)+';')<out.index('while')

def test_dynamic_count_cached_before_body_changes_source():
    t,key,_=repeat_tree();limit=variable(t,'Limit');replace_arg(t,key,0,limit)
    call=t.nodes[key].find('FunctionCall');body=t.nodes[('',call.get('Type'),call.get('Id'))]
    body.find('ScriptCode').text='gv_Limit = 0;\ngv_Hits = gv_Hits + 1;'
    out=t.body(key);frontend(out)
    caches=re.findall(r'(\w+) = gv_Limit;',out);assert len(caches)==1
    assert out.index(caches[0]+' = gv_Limit;')<out.index('while')<out.index('gv_Limit = 0;')
    condition=re.search(r'while[^\{]+',out).group(0);assert caches[0] in condition and 'gv_Limit' not in condition

def test_count_function_is_evaluated_once_at_action_position():
    t,key,_=repeat_tree();replace_arg(t,key,0,script(t,'ProbeCount()'))
    out=t.body(key);frontend(out);assert out.count('ProbeCount()')==1
    assert out.index('ProbeCount()')<out.index('while')

def test_break_remains_inside_counted_loop_and_depth_restores():
    t,key,_=repeat_tree(breaking=True);out=t.body(key);frontend(out)
    assert out.index('while')<out.index('break;')<out.rindex(' + 1;')
    assert t.generator.loop_depth==0
    with pytest.raises(SC2Error):t.body(t.call(t.stop))

def test_nested_repeat_uses_distinct_hoisted_caches():
    t,key,_=repeat_tree();replace_arg(t,key,0,variable(t,'Limit'))
    outer=add_repeat(t,'2',[key]);out=t.body(outer);frontend(out)
    temps=re.findall(r'^int (\w+);$',out,re.M);assert len(temps)==len(set(temps))==4
    assert out.count('while')==2 and t.generator.loop_depth==0

@pytest.mark.parametrize('bad',['template','library','count-type','role','missing-break','extra-field'])
def test_unverified_repeat_shape_fails_closed(bad):
    t,key,f=repeat_tree()
    if bad=='template':f.find('ScriptCode').text=TEMPLATE.replace('<=','<')
    elif bad=='library':
        foreign=('Other','FunctionDef','00000349');t.nodes[foreign]=f
        t.nodes[key].find('FunctionDef').set('Library','Other')
    elif bad=='count-type':t.nodes['Ntve','ParamDef','00000677'].find('ParameterType/Type').set('Value','fixed')
    elif bad=='role':t.nodes['Ntve','SubFuncType','00000008'].find('Identifier').text='foreign'
    elif bad=='missing-break':f.remove(f.find('FlagAllowBreak'))
    else:E.SubElement(f,'FutureExecution')
    with pytest.raises(SC2Error):t.body(key)
    assert t.generator.loop_depth==0

def test_repeat_cannot_be_an_expression_or_borrow_an_outer_body_scope():
    t,key,_=repeat_tree()
    with pytest.raises(SC2Error):t.generator.call(t.doc,key,t.nodes[key],False)
    assert getattr(t.generator,'loop_depth',0)==0
