from types import SimpleNamespace
from xml.etree import ElementTree as E
import pytest
from sc2_mcp.trigger_pipeline import registered_include_headers
from sc2_mcp.errors import SC2Error


def target(registered=True,code='include "Scripts/UI/hero_panel.galaxy"'):
    root=E.fromstring('<TriggerData><Library Id="WCUI"><Root><Item Type="Category" Id="C"/></Root></Library></TriggerData>')
    cat=E.fromstring('<Element Type="Category" Id="C"/>')
    if registered:E.SubElement(cat,'Item',Type='CustomScript',Id='S')
    script=E.fromstring('<Element Type="CustomScript" Id="S"><ScriptCode/></Element>');script.find('ScriptCode').text=code
    return SimpleNamespace(documents=[SimpleNamespace(root=root,elements={('WCUI','Category','C'):cat,('WCUI','CustomScript','S'):script})])


def test_only_registered_gui_includes_are_active():
    files={'scripts/ui/hero_panel.galaxy':'void Hero() {}'}
    assert registered_include_headers(target(),files)==list(files)
    assert registered_include_headers(target(False),files)==[]


def test_missing_registered_include_fails_closed():
    with pytest.raises(SC2Error,match='registered GUI include missing'):
        registered_include_headers(target(),{})


def test_arbitrary_custom_script_is_not_promoted_to_header():
    assert registered_include_headers(target(code='DoSomething();'),{})==[]
