from xml.etree import ElementTree as E
import pytest
from sc2_mcp.trigger_author import Author
from sc2_mcp.errors import SC2Error

def make(tmp_path,objects):
    (tmp_path/'Objects').write_text(objects,encoding='utf-8')
    a=Author.__new__(Author);a.root=tmp_path
    return a

@pytest.mark.parametrize('kind,tag',[('unit','ObjectUnit'),('point','ObjectPoint')])
def test_existing_placed_resource_keeps_native_gui_shape(tmp_path,kind,tag):
    a=make(tmp_path,f'<PlacedObjects><{tag} Id="645"/></PlacedObjects>')
    nodes,t=a.expression({kind:645},'test',kind)
    assert t==kind
    assert [(x.tag,x.attrib) for x in nodes]==[('ValueType',{'Type':kind}),('ValueId',{'Id':'645'})]

@pytest.mark.parametrize('objects,expr',[
    ('<PlacedObjects/>',{'unit':645}),
    ('<PlacedObjects><ObjectPoint Id="645"/></PlacedObjects>',{'unit':645}),
    ('<PlacedObjects><ObjectUnit Id="645"/><ObjectUnit Id="645"/></PlacedObjects>',{'unit':645}),
    ('<PlacedObjects/>',{'unit':'645;bad'}),
    ('<PlacedObjects/>',{'unit':645,'literal':0}),
])
def test_unknown_or_ambiguous_resource_fails(tmp_path,objects,expr):
    a=make(tmp_path,objects)
    with pytest.raises(SC2Error):a.expression(expr,'test','unit')
