from xml.etree import ElementTree as E
from types import SimpleNamespace
import pytest
from sc2_mcp.errors import SC2Error
from test_trigger_codegen_stop_looping import Tree

def queue(t,code='TriggerQueueEnter();\n#SUBFUNCS(Actions)\nTriggerQueueExit();'):
    key=t.definition('ActionQueueAdd',['Actions'],ident='74DFFAD8')
    E.SubElement(t.nodes[key],'ScriptCode').text=code
    t.generator.mapping=lambda:SimpleNamespace(bind=lambda name,*args:name+'()')
    return key

def test_native_queue_keeps_order_and_native_boundaries():
    t=Tree();q=queue(t)
    marker=t.definition('Marker');E.SubElement(t.nodes[marker],'FlagCustomScript')
    a=t.call(marker);E.SubElement(t.nodes[a],'ScriptCode').text='Visit();'
    assert t.body(t.call(q,{'Actions':[a]}))=='TriggerQueueEnter();\nVisit();\nTriggerQueueExit();'

def test_changed_template_is_not_approximated():
    t=Tree();q=queue(t,'Different();#SUBFUNCS(Actions)')
    with pytest.raises(SC2Error):t.body(t.call(q))
