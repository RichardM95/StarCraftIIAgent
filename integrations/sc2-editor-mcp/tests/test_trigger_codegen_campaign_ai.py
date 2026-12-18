from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_codegen import Generator


def fixture(tmp_path):
    gen = Generator.__new__(Generator)
    gen.external_libraries = {'Ntve'}
    gen.target = SimpleNamespace()
    gen.campaign_ai = set()
    gen.resource_inputs = {}
    doc = SimpleNamespace(component=tmp_path, path=str(tmp_path / 'Triggers'), elements={}, sha256='fixture')
    def resolve(ref, document, scope):
        k = (ref.get('Library', scope[0]), ref.get('Type'), ref.get('Id'))
        return doc, k, doc.elements[k]
    gen.resolve = resolve
    return gen, doc


def action(gen, doc, fid, name, params, statement=True):
    call = ET.fromstring(f'<Element><FunctionDef Type="FunctionDef" Library="Ntve" Id="{fid}"/></Element>')
    fun = ET.fromstring(f'<Element><Identifier>{name}</Identifier><FlagAction/><FlagCustomAI/></Element>')
    doc.elements['Ntve','FunctionDef',fid] = fun
    for pid, typ, val in params:
        ET.SubElement(fun, 'Parameter', Type='ParamDef', Library='Ntve', Id=pid)
        pd = ET.fromstring(f'<Element><ParameterType><Type Value="{typ}"/></ParameterType></Element>')
        doc.elements['Ntve','ParamDef',pid] = pd
        arg = ET.fromstring(f'<Element><ParameterDef Type="ParamDef" Library="Ntve" Id="{pid}"/></Element>')
        arg.set('result', val)
        doc.elements['','Param',pid] = arg
        call.insert(1, ET.Element('Parameter', Type='Param', Id=pid))
    if not statement:
        fun.remove(fun.find('FlagCustomAI'))
        fun.remove(fun.find('FlagAction'))
        ET.SubElement(fun,'FlagOperator')
        ET.SubElement(ET.SubElement(fun,'ReturnType'),'Type',Value='string')
    gen.expr = lambda d,k,e: e.get('result')
    return gen._call(doc, ('','FunctionCall','11111111'), call, statement)


def test_ai_actions_use_definition_order(tmp_path):
    gen, doc = fixture(tmp_path)
    gen.campaign_ai.add('aiA6290BBE')
    ai = '"aiA6290BBE"'
    assert action(gen,doc,'D8A21F36','cai_start',[('4F3FEDDF','aidef',ai),('E3FCBA53','int','10')]) == 'cai_start("aiA6290BBE", 10);'
    assert action(gen,doc,'898E65C3','cai_waves_stop',[('9904C380','aidef',ai)]) == 'cai_waves_stop("aiA6290BBE");'
    with pytest.raises(SC2Error):
        action(gen,doc,'898E65C3','cai_waves_stop',[('9904C380','aidef','"aiBAD00000"')])


def test_font_style_is_a_string(tmp_path):
    gen, doc = fixture(tmp_path)
    assert action(gen,doc,'DF489D52','StringToText24',[('D40AB0B4','fontstyle','"Kicker_Zerg"')],False) == '("Kicker_Zerg")'


def test_ai_literal_requires_map_definition_and_script(tmp_path):
    gen, doc = fixture(tmp_path)
    key = ('', 'Param', '7B232DB2')
    arg = ET.fromstring('<Element><Value>aiA6290BBE</Value><ValueType Type="aidef"/></Element>')
    with pytest.raises(SC2Error):
        gen.expr(doc, key, arg)
    (tmp_path / 'CustomAI').write_text('<AIData><Definition Id="A6290BBE"/></AIData>')
    with pytest.raises(SC2Error):
        gen.expr(doc, key, arg)
    (tmp_path / 'aiA6290BBE.galaxy').write_text('void aiA6290BBE_start(int p) {}')
    assert gen.expr(doc, key, arg) == '"aiA6290BBE"'
    assert gen.campaign_ai == {'aiA6290BBE'}
    assert gen.resource_inputs[str(tmp_path / 'CustomAI')]['kind'] == 'CustomAI'
    for invalid in ('ai12345678', '../aiA6290BBE', 'aiA6290BBE"'):
        arg.find('Value').text = invalid
        with pytest.raises(SC2Error):
            gen.expr(doc, key, arg)
