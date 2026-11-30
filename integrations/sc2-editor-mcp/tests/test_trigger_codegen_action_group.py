"""Exact official ActionGroup only: comments label the GUI, actions preserve order."""
from xml.etree import ElementTree as E
import pytest
from sc2_mcp.errors import SC2Error
from test_trigger_codegen_player_group_loop import PlayerTree,temps

def group(t,children=(),comment='label'):
    f=t.definition('ActionGroup',ident='75796BFD');n=t.nodes[f]
    E.SubElement(n,'Label',Type='Label',Library='Ntve',Id='00000002')
    E.SubElement(n,'FlagSubFunctions');E.SubElement(n,'ScriptCode').text='\n #SUBFUNCS(actions)\n'
    pd=t.put('ParamDef','Ntve','459BACBC');p=t.nodes[pd];E.SubElement(p,'Identifier').text='comment'
    E.SubElement(E.SubElement(p,'ParameterType'),'Type',Value='string');t.ref(n,'Parameter',pd)
    role=t.put('SubFuncType','Ntve','C4F06699');s=t.nodes[role];E.SubElement(s,'Identifier').text='actions';E.SubElement(s,'Action');t.ref(n,'SubFunctionType',role)
    c=t.call(f,{'actions':children});arg=t.put('Param');p=t.nodes[arg];t.ref(p,'ParameterDef',pd)
    E.SubElement(p,'ValueType',Type='string');E.SubElement(p,'Value').text=comment;t.ref(t.nodes[c],'Parameter',arg)
    return c,f,pd,role

def test_action_group_flattens_actions_in_order_without_label_code():
    t=PlayerTree();c,_,_,_=group(t,[t.script('First();'),t.script('Second();')],'not executable')
    assert t.body_calls(c)=='First();\nSecond();'

def test_empty_action_group_is_empty():
    t=PlayerTree();assert t.body_calls(group(t)[0])==''

def test_group_inside_player_loop_preserves_cursor_and_break_scope():
    t=PlayerTree();c,_,_,_=group(t,[t.probe('InsideGroup',t.call(t.alias)),t.call(t.stop)])
    out=t.body_calls(t.player_loop(t.variable('Group'),[c]));cursor,_=temps(out)[0]
    assert 'InsideGroup('+cursor+');' in out and out.count('break;')==2

@pytest.mark.parametrize('mutation',['name','template','param','role','library','native','missing-action','unknown-flag','duplicate-template'])
def test_unverified_action_group_is_rejected(mutation):
    t=PlayerTree();c,f,pd,role=group(t)
    if mutation=='name':t.nodes[f].find('Identifier').text='OtherGroup'
    elif mutation=='template':t.nodes[f].find('ScriptCode').text='DoSomething(); #SUBFUNCS(actions)'
    elif mutation=='param':t.nodes[pd].find('ParameterType/Type').set('Value','int')
    elif mutation=='role':t.nodes[role].find('Identifier').text='other'
    elif mutation=='native':E.SubElement(t.nodes[f],'FlagNative')
    elif mutation=='missing-action':t.nodes[role].remove(t.nodes[role].find('Action'))
    elif mutation=='unknown-flag':E.SubElement(t.nodes[f],'FlagThread')
    elif mutation=='duplicate-template':E.SubElement(t.nodes[f],'ScriptCode').text='#SUBFUNCS(actions)'
    else:
        other=('Other','FunctionDef','75796BFD');t.nodes[other]=t.nodes[f]
        t.nodes[c].find('FunctionDef').set('Library','Other')
    with pytest.raises(SC2Error):t.body_calls(c)
