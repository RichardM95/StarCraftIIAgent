import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sc2_gui_audit import audit


def sample(body='', parameter='', extra=''):
    return ET.fromstring(f"""<TriggerData><Library Id="A">
      <Root><Item Type="Trigger" Id="T"/></Root>
      <Element Type="Trigger" Id="T"><Identifier>Periodic</Identifier>
         <Action Type="FunctionCall" Id="C"/></Element>
      <Element Type="FunctionCall" Id="C">{body}<Parameter Type="Param" Id="P"/></Element>
      <Element Type="Param" Id="P">{parameter}</Element>
      {extra}</Library></TriggerData>""")


class GuiPolicy(unittest.TestCase):
    def test_delta_and_exception(self):
        original = sample()
        added = sample('<FunctionDef Library="Ntve" Type="FunctionDef" Id="00000123"/>'
                       '<ScriptCode>return;</ScriptCode>')
        report = audit(added, original)
        self.assertEqual(report['blocked'], ['A/FunctionCall/C'])
        self.assertEqual(report['scripts'][0]['owners'], [{'id':'A/Trigger/T','name':'Periodic'}])
        self.assertEqual(report['count'], 1)
        self.assertFalse(audit(added, added)['blocked'])
        self.assertFalse(audit(added, original, mode='report')['blocked'])
        self.assertTrue(audit(added, original, reason='  ')['blocked'])
        self.assertFalse(audit(added, original, reason='unsupported native')['blocked'])
        self.assertTrue(audit(added, added, mode='pure', reason='exception')['blocked'])
        removed = audit(original, added, mode='pure')
        self.assertEqual(removed['count'], 0)
        self.assertEqual(removed['scripts'][0]['status'], 'removed')
        self.assertFalse(removed['blocked'])

    def test_parameter_owner_and_changed_body(self):
        before = sample(parameter='<CustomType/><ScriptCode>1</ScriptCode>')
        after = sample(parameter='<CustomType/><ScriptCode>2</ScriptCode>')
        report = audit(after, before, scope='A/Trigger/T')
        self.assertEqual(report['blocked'], ['A/Param/P'])
        self.assertEqual(report['scripts'][0]['status'], 'modified')
        with self.assertRaises(ValueError):
            audit(after, scope='A/Trigger/typo')

    def test_standalone_and_action_without_body(self):
        source = sample('<FunctionDef Library="Ntve" Type="FunctionDef" Id="00000123"/>',
                        extra='<Element Type="CustomScript" Id="S"/>')
        self.assertEqual(audit(source)['count'], 2)
        self.assertEqual(audit(source, mode='pure', scope='A/CustomScript/S')['blocked'],
                         ['A/CustomScript/S'])

    def test_editor_metadata_and_layout(self):
        gui = sample('<FunctionDef Library="Other" Type="FunctionDef" Id="00000123"/>',
                     '<ExpressionCode Value="Kills"/><Variable Type="Variable" Id="missing"/>',
                     '<Element Type="Comment" Id="M"><Text>ScriptCode</Text></Element>'
                     '<Element Type="FunctionDef" Id="F"><FlagNative/></Element>')
        report = audit(gui, names={}, mode='pure')
        self.assertFalse(report['blocked'])
        self.assertEqual({item[0] for item in report['layout_examples']},
                         {'missing_reference','missing_name','ungrouped'})

    def test_map_root(self):
        raw = ET.fromstring('<TriggerData><Root><Item Type="Trigger" Id="X"/></Root>'
                            '<Element Type="Trigger" Id="X"><ScriptCode>foo();</ScriptCode></Element></TriggerData>')
        self.assertEqual(audit(raw, mode='pure', scope='/Trigger/X')['blocked'], ['/Trigger/X'])
