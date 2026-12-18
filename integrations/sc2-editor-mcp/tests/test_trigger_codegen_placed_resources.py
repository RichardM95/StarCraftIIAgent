"""Exact typed Objects references, observed in the native TRaynor01 script."""
from types import SimpleNamespace
from xml.etree import ElementTree as E
import pytest
from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.errors import SC2Error

def test_char_map_group_reference(tmp_path):
    g, d = context(tmp_path, '<PlacedObjects/>')
    e = E.fromstring('<Element Type="Param" Id="9AC99A76"><ParameterDef Type="ParamDef" Library="Ntve" Id="F96B466D"/><ValueType Type="unitgroup"/><ValueId Id="1"/></Element>')
    assert g.expr(d, ('', 'Param', '9AC99A76'), e) == 'UnitGroupFromId(1)'
    for value in ('-1', '0', '2147483648', '1 + 1'):
        e.find('ValueId').set('Id', value)
        with pytest.raises(SC2Error):
            g.expr(d, ('', 'Param', '9AC99A76'), e)


def context(tmp_path,objects):
    (tmp_path/'Objects').write_text(objects,encoding='utf-8')
    g=Generator.__new__(Generator);g.resource_inputs={}
    g.mapping=lambda:SimpleNamespace(aliases={'actormsg':'string','timeofday':'string','filepath':'string'},bind=lambda name,kind,types,args,*rest:name+'('+','.join(args)+')')
    return g,SimpleNamespace(component=tmp_path,path=tmp_path/'Triggers')

@pytest.mark.parametrize('kind,tag,call',[('unit','ObjectUnit','UnitFromId'),('point','ObjectPoint','PointFromId'),('camerainfo','ObjectCamera','CameraInfoFromId'),('doodad','ObjectDoodad','DoodadFromId')])
def test_actual_typed_placed_resource(tmp_path,kind,tag,call):
    g,d=context(tmp_path,f'<PlacedObjects><{tag} Id="645"/></PlacedObjects>')
    e=E.fromstring(f'<Element Type="Param" Id="A"><ValueType Type="{kind}"/><ValueId Id="645"/></Element>')
    assert g.expr(d,('','Param','A'),e)==call+'(645)'
    assert g.resource_inputs[str(tmp_path/'Objects')]['kind']=='Objects'

@pytest.mark.parametrize('objects,value',[
    ('<PlacedObjects/>','<ValueId Id="645"/>'),
    ('<PlacedObjects><ObjectPoint Id="645"/></PlacedObjects>','<ValueId Id="645"/>'),
    ('<PlacedObjects><ObjectUnit Id="645"/><ObjectUnit Id="645"/></PlacedObjects>','<ValueId Id="645"/>'),
    ('<PlacedObjects><ObjectUnit Id="645"/></PlacedObjects>','<ValueId Id="645"/><Value>false</Value>'),
    ('<PlacedObjects><ObjectUnit Id="645"/></PlacedObjects>','<ValueId Id="645"/><ValueId Id="645"/>'),
])
def test_invalid_resource_fails_closed(tmp_path,objects,value):
    g,d=context(tmp_path,objects)
    e=E.fromstring('<Element Type="Param" Id="A"><ValueType Type="unit"/>'+value+'</Element>')
    with pytest.raises(SC2Error):g.expr(d,('','Param','A'),e)

@pytest.mark.parametrize('index,expected',[('', '0'),('<ValueId Id="2"/>','2'),('<ValueTypeInfo Value="0"/>','0')])
def test_ability_command_default_and_explicit_index(tmp_path,index,expected):
    g,d=context(tmp_path,'<PlacedObjects/>')
    e=E.fromstring('<Element Type="Param" Id="A"><Value>WraithCloak</Value><ValueType Type="abilcmd"/>'+index+'</Element>')
    assert g.expr(d,('','Param','A'),e)=='AbilityCommand("WraithCloak",'+expected+')'

def test_native_quoted_model_animation(tmp_path):
    g,d=context(tmp_path,'<PlacedObjects/>')
    e=E.fromstring('<Element Type="Param" Id="A"><Value>"Stand Work"</Value><ValueType Type="modelanim"/></Element>')
    assert g.expr(d,('','Param','A'),e)=='"Stand Work"'

def test_literal_actor_message_uses_bound_string_alias(tmp_path):
    g,d=context(tmp_path,'<PlacedObjects/>')
    e=E.fromstring('<Element Type="Param" Id="A"><Value>StatusSet MarinePortrait 7</Value><ValueType Type="actormsg"/></Element>')
    assert g.expr(d,('','Param','A'),e)=='"StatusSet MarinePortrait 7"'


def test_timeofday_uses_active_string_alias(tmp_path):
    g,d=context(tmp_path,'<PlacedObjects/>')
    e=E.fromstring('<Element Type="Param" Id="A"><Value>08:00:00</Value><ValueType Type="timeofday"/></Element>')
    assert g.expr(d,('','Param','A'),e)=='"08:00:00"'


@pytest.mark.parametrize('kind,value,metadata,expected',[
    ('filepath',r'Assets\Textures\video.ogv','<ValueTypeInfo Value="9"/>','"Assets\\\\Textures\\\\video.ogv"'),
    ('soundlink','TRaynor02Civilian400028','','SoundLink("TRaynor02Civilian400028",-1)'),
    ('convstateindex','"StoryTips|Raynor01_Marines"','','"StoryTips|Raynor01_Marines"'),
    ('color','255,255,0,0','','ColorWithAlpha(100.00000000,100.00000000,0.00000000,0.00000000)'),
])
def test_observed_native_map_literals(tmp_path,kind,value,metadata,expected):
    g,d=context(tmp_path,'<PlacedObjects/>')
    e=E.fromstring(f'<Element Type="Param" Id="A"><Value>{value}</Value><ValueType Type="{kind}"/>{metadata}</Element>')
    assert g.expr(d,('','Param','A'),e)==expected

def test_native_valuepreset_reference(tmp_path):
    g,d=context(tmp_path,'<PlacedObjects/>')
    v=E.fromstring('<Element Type="PresetValue" Id="V"><Value>c_animFlagPlayForever</Value></Element>')
    g.resolve=lambda ref,doc,key:(d,('Ntve','PresetValue','V'),v)
    e=E.fromstring('<Element Type="Param" Id="A"><ValueType Type="preset"/><ValuePreset Type="PresetValue" Library="Ntve" Id="V"/></Element>')
    assert g.expr(d,('','Param','A'),e)=='c_animFlagPlayForever'

@pytest.mark.parametrize('header,success',[
    ('const int libNtve_ge_AllianceSetting_Enemy = 5;',True),
    ('// const int libNtve_ge_AllianceSetting_Enemy = 5;',False),
    ('const int libNtve_ge_AllianceSetting_Other = 5;',False),
])
def test_named_native_preset_requires_real_active_header(tmp_path,header,success):
    g,d=context(tmp_path,'<PlacedObjects/>')
    preset=E.fromstring('<Element Type="Preset" Id="P"><Identifier>AllianceSetting</Identifier><PresetInteger/><BaseType Value="int"/><PresetGenConstVar/><Item Type="PresetValue" Library="Ntve" Id="V"/></Element>')
    value=E.fromstring('<Element Type="PresetValue" Id="V"><Identifier>Enemy</Identifier></Element>')
    d.elements={('Ntve','Preset','P'):preset,('Ntve','PresetValue','V'):value}
    g.resolve=lambda ref,doc,key:(d,('Ntve','PresetValue','V'),value)
    g.mapping=lambda:SimpleNamespace(active={'header'},files={'header':header})
    e=E.fromstring('<Element Type="Param" Id="A"><Preset Type="PresetValue" Library="Ntve" Id="V"/></Element>')
    if success:assert g.expr(d,('','Param','A'),e)=='libNtve_ge_AllianceSetting_Enemy'
    else:
        with pytest.raises(SC2Error):g.expr(d,('','Param','A'),e)
