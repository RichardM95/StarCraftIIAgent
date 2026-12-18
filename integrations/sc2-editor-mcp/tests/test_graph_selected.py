import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.graph_world import SceneCatalog, COOP
from sc2_mcp.graph_inference import Inference


def test_global_signal_mismatch_is_only_a_diagnostic():
    defs={n:ET.fromstring(f'''<CActorUnit id="{n}">
        <On Terms="ActorCreation" Send="RefSet ::global.Unit ::Self"/>
        <On Terms="Signal.*.Match; IsStatus Taken 0" Send="StatusSet Taken 1"/>
    </CActorUnit>''') for n in ('Ground','Air')}
    state=Inference(SimpleNamespace(m=SimpleNamespace(defs=defs,clock=10),catalog=SimpleNamespace()))
    state.signal_gap(3,'::global.AOEUnit','Signal Match')
    state.signal_gap(3,'::global.Unit','Signal Match')
    assert len(state.log)==1
    assert state.log[0]['listeners']==[dict(actor=n,registered='::global.Unit') for n in ('Air','Ground')]
    assert not state.index()[0].get('::global.AOEUnit')


@pytest.mark.parametrize('active',[True,False])
def test_unit_type_dependency(tmp_path,active):
    class Coop:
        def read(self,path):
            if path==COOP+'validatordata.xml':
                return b'<Catalog><CValidatorUnitType id="V"><Value value="Ship"/></CValidatorUnitType></Catalog>'
            assert not active and path==COOP+'unitdata.xml'
            return b'<Catalog><CUnit id="Ship"/><CUnit id="Unrelated"/></Catalog>'
    scene=SceneCatalog(tmp_path,[])
    if active:
        scene.units['Ship']=ET.Element('Active')
    refs=scene.select_references(Coop(),{},['Validator:V'])
    assert refs['Unit:Ship']==('active' if active else COOP+'unitdata.xml')
    assert ('Ship' in scene.ref_units) is not active
    assert 'Unrelated' not in scene.units


class Reader:
    def read(self,path):
        return {
            COOP+'actordata.xml':b'''<Catalog>
                <CActorModel id="Child" parent="Base"/>
                <CActorModel id="Base"><On Send="Create Fx"/></CActorModel>
                <CActorSound id="Fx"><Sound value="Clip"/><On Send="Create Child"/></CActorSound>
                <CActorModel id="Other"/><CActorModel id="Removed" removed="1"/>
            </Catalog>''',
            COOP+'sounddata.xml':b'<Catalog><CSound id="Clip"/></Catalog>',
            COOP+'validatordata.xml':b'<Catalog><CValidatorUnitType id="V"/></Catalog>'
        }[path]


def test_reference_closure(tmp_path):
    scene=SceneCatalog(tmp_path,[])
    sources=scene.select_references(Reader(),{},['Actor:Child','Validator:V','Actor:Removed'])
    assert set(scene.references)=={'Child','Base','Fx'}
    assert scene.references['Base'].find('On').get('_owner')=='Base'
    assert sources['Actor:Removed']=='missing'
    assert sources['Sound:Clip']==COOP+'sounddata.xml'
    assert scene.ref_sounds=={'Clip'}
    assert ('validator','V') in scene.reference_checks


def test_selected_active_wins(tmp_path):
    scene=SceneCatalog(tmp_path,[])
    scene.conditions['V']=ET.Element('Active')
    sources=scene.select_references(Reader(),{'Base':object()},['Actor:Child','Validator:V'])
    assert sources['Actor:Base']==sources['Validator:V']=='active'
    assert set(scene.references)=={'Child'}
    assert scene.conditions['V'].tag=='Active'


@pytest.mark.parametrize('ids',[[],['Unit:X'],[1],['Sound:'],['Actor:X']*65,'Actor:X'])
def test_invalid_selection(tmp_path,ids):
    with pytest.raises(SC2Error):
        SceneCatalog(tmp_path,[]).select_references(Reader(),{},ids)
