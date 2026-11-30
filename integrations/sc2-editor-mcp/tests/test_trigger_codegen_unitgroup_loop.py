from types import SimpleNamespace
from xml.etree import ElementTree as E
import pytest
from sc2_mcp.errors import SC2Error
from test_trigger_codegen_stop_looping import Tree

TEMPLATE='''#AUTOVAR(g, unitgroup) = #PARAM(group);
#AUTOVAR(u) = UnitGroupCount(#AUTOVAR(g), c_unitCountAll);
for (;; #AUTOVAR(u) -= 1) {
 #AUTOVAR(var, unit) = UnitGroupUnitFromEnd(#AUTOVAR(g), #AUTOVAR(u));
 if (#AUTOVAR(var) == null) { break; }
 #SUBFUNCS(actions)
}'''
def setup():
    t=Tree();loop=t.definition('PickEachUnitInGroup',ident='C4DC760C')
    E.SubElement(t.nodes[loop],'FlagSubFunctions');E.SubElement(t.nodes[loop],'FlagAllowBreak')
    E.SubElement(t.nodes[loop],'ScriptCode').text=TEMPLATE
    slot=t.put('ParamDef','Ntve','F96B466D');E.SubElement(t.nodes[slot],'Identifier').text='group';t.ref(t.nodes[loop],'Parameter',slot)
    role=t.put('SubFuncType','Ntve','9441B8B5');E.SubElement(t.nodes[role],'Identifier').text='actions';E.SubElement(t.nodes[role],'Action');t.ref(t.nodes[loop],'SubFunctionType',role)
    cursor=t.definition('UnitGroupLoopCurrent',ident='19CE733E');E.SubElement(t.nodes[cursor],'ScriptCode').text='#AUTOVAR(var,ancestor:PickEachUnitInGroup)'
    t.generator.mapping=lambda:SimpleNamespace(bind=lambda name,kind,types,args,*rest:name+'('+', '.join(args)+')')
    return t,loop,cursor,slot

def make_loop(t,definition,slot,actions=()):
    call=t.call(definition,{'actions':list(actions)})
    p=t.put('Param');t.ref(t.nodes[p],'ParameterDef',slot);E.SubElement(t.nodes[p],'Value').text='testGroup';E.SubElement(t.nodes[p],'ValueType',Type='string');t.ref(t.nodes[call],'Parameter',p)
    return call

def test_exact_loop_declares_handles_at_function_top():
    t,loop,cursor,slot=setup();code=t.body(make_loop(t,loop,slot))
    assert code.startswith('unitgroup autoUnit_')
    assert 'UnitGroupUnitFromEnd(' in code
    assert 'c_unitCountAll' in code
    assert 'while (true)' in code

def test_cursor_outside_loop_fails():
    t,loop,cursor,slot=setup();c=t.call(cursor)
    with pytest.raises(SC2Error):t.generator.call(t.doc,c,t.nodes[c],False)

def test_foreign_branch_or_changed_macro_fails():
    t,loop,cursor,slot=setup();t.nodes[loop].find('ScriptCode').text='Unsupported();'
    with pytest.raises(SC2Error):t.body(make_loop(t,loop,slot))

def test_nested_break_scope_is_restored():
    t,loop,cursor,slot=setup();inner=make_loop(t,loop,slot,[t.call(t.stop)]);outer=make_loop(t,loop,slot,[inner])
    code=t.body(outer);assert code.count('UnitGroupUnitFromEnd(')==2
    assert t.generator.unitgroup_cursor is None
    assert t.generator.loop_depth==0
