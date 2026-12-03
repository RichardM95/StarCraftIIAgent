"""Regressions against the isolated B98370 editor-save fixture."""
import json
from pathlib import Path
from xml.etree import ElementTree as E

import pytest

from sc2_mcp.errors import SC2Error
from sc2_mcp.trigger_codegen import Generator
from sc2_mcp.trigger_pipeline import target_for
from test_trigger_coverage import gui_target


SAVED = json.loads((Path(__file__).parent / 'fixtures/trigger-pipeline/editor-98370-coverage.json').read_text(encoding='utf-8'))


def fixture(tmp_path):
    root, mods = gui_target(tmp_path)
    (root / 'Triggers').write_text(SAVED['triggers_xml'], encoding='utf-8')
    (mods / 'Core.SC2Mod/Base.SC2Data/TriggerLibs/NativeLib.TriggerLib').write_text(SAVED['native_subset_xml'], encoding='utf-8')
    return root, mods


def test_native_saved_control_flow_thread_and_array_forms(tmp_path):
    root, mods = fixture(tmp_path)
    result = Generator(target_for(root, str(mods))).generate()
    source = result['source']
    native = SAVED['native_galaxy']
    for text in ['int[3] gv_Items;', 'gf_ThreadValue(17);', 'continue;',
                 'gv_MatchedMask = gv_MatchedMask + 64;', 'TriggerAddEventMapInit(gt_CoverageProbe);']:
        assert text in source and text in native
    assert source.index('gv_Items_InitArray();', source.index('void InitMap()')) < source.index('TriggerCreate(', source.index('void InitMap()'))
    assert source.count('= 2;') == 1  # selector cache; repeated cases do not reevaluate it
    assert 'return true;' in source[source.index('bool auto_gf_ThreadValue_TriggerFunc'):]
    assert result['bank_preloads'] == [{'name': 'OfflineCoverageFixture', 'player': 1}]
    assert E.fromstring(SAVED['bank_list_xml']).find('Bank').attrib == {'Name': 'OfflineCoverageFixture', 'Player': '1'}
    assert 'BankPreload(' not in source and 'BankPreload(' not in native


@pytest.mark.parametrize('value', ['0', '17', 'NextPlayer()'])
def test_bank_preload_rejects_unverified_player_forms(tmp_path, value):
    root, mods = fixture(tmp_path)
    tree = E.parse(root / 'Triggers')
    tree.find("Element[@Id='CF900005']/Value").text = value
    tree.write(root / 'Triggers', encoding='utf-8')
    with pytest.raises(SC2Error):
        Generator(target_for(root, str(mods))).generate()
