"""Offline regressions for the rule registry and independent GUI snapshots."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from sc2_test_process import run as run_test_process
import repair_duplicate_trigger_ids as ids
import verify_attack_wave_modifier_scaling as wave
import sc2


COLLISION = b"""<TriggerData>
<Element Type="Trigger" Id="ABCDEF12"><Parameter Id='ABCDEF12' Type='Param'/></Element>
<Element Id="ABCDEF12" Type="Param"/>
<!-- Type="Param" Id="ABCDEF12" -->
<Library Id="Other"><Element Type="Param" Id="ABCDEF12"/></Library>
</TriggerData>"""


def gui():
    root = ET.Element("TriggerData")
    seq = 0

    def element(kind):
        nonlocal seq
        seq += 1
        return ET.SubElement(root, "Element", Type=kind, Id=f"{seq:08X}")

    def call(library, ident):
        node = element("FunctionCall")
        ET.SubElement(node, "FunctionDef", Type="FunctionDef", Library=library, Id=ident)
        return node

    def arg(owner, library, definition, value):
        param = element("Param")
        ET.SubElement(owner, "Parameter", **param.attrib)
        ET.SubElement(param, "ParameterDef", Type="ParamDef", Library=library, Id=definition)
        if isinstance(value, int):
            ET.SubElement(param, "Value").text = str(value)
            ET.SubElement(param, "ValueType", Type="int")
        else:
            ET.SubElement(param, "FunctionCall", **value.attrib)

    action = call("Ntve", "253D7FAD")
    for key, count in zip(("A166DBF3", "24D9A2D7", "AD14DE85", "B52CD455"), (8, 1, 5, 4)):
        modifier = call("67AA1763", "4F54E5A0")
        arg(modifier, "67AA1763", "4D4D221F", count)
        arg(action, "Ntve", key, modifier)
    flex = call("67AA1763", "6EB258E9")
    mod = call("67AA1763", "4F54E5A0")
    diff = call("Lotv", "A6DBDC2B")
    for key, count in zip(wave.DIFF_IDS, (2, 5, 8, 12)):
        arg(diff, "Lotv", key, count)
    arg(mod, "67AA1763", "4D4D221F", diff)
    arg(flex, "67AA1763", "E7457FB6", mod)
    ET.SubElement(root, "ScriptCode").text = (
        "lib67AA1763_gf_AttackWaveModifier(libLotv_gf_DifficultyValueInt2(1, 4, 5, 8));")
    ET.indent(root, space="    ")
    return ET.tostring(root, encoding="unicode").replace(" />", "/>")


class GuiChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.before = Path(temp.name) / "before"
        self.after = Path(temp.name) / "Triggers"

    def test_typed_candidate_only(self):
        raw = b"\xef\xbb\xbf" + COLLISION.replace(b"\n", b"\r\n")
        self.before.write_bytes(raw)
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(ids.main([str(self.before)]), 0)
            self.assertFalse(self.after.exists())
            self.assertEqual(sc2.main(["check", "--rule", "trigger.ids", "--target", str(self.before)]), 1)
            args = [str(self.before), "--apply", "--output", str(self.after), "--id", "ABCDEF12"]
            self.assertEqual(ids.main(args), 0)
            self.assertEqual(ids.main(args), 2)
        self.assertEqual(self.before.read_bytes(), raw)
        candidate = self.after.read_bytes()
        self.assertEqual(candidate, ids.repair(raw)[0])
        self.assertEqual(ids.repair(candidate)[1], [])
        self.assertEqual(candidate.count(b"ABCDEF12"), 3)
        self.assertTrue(candidate.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(candidate.count(b"\r\n"), raw.count(b"\r\n"))

    def test_refuse_ambiguous_or_unsafe(self):
        for raw in (COLLISION.replace(b'Type="Trigger"', b'Type="Param"'),
                    COLLISION.replace(b"Type='Param'", b""),
                    COLLISION.replace(b"Type='Param'", b"Type='Other'")):
            with self.assertRaises(ValueError):
                ids.repair(raw)
        self.before.write_bytes(COLLISION)
        folder = self.before.parent / "Original.SC2Map"
        folder.mkdir()
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(ids.main([str(self.before), "--apply", "--output", str(folder / "Triggers")]), 2)
        self.assertFalse((folder / "Triggers").exists())

    def test_real_scaler_and_negative_controls(self):
        self.after.write_text(gui(), encoding="utf-8")
        script = TOOLS.parent / "skills/sc2-attack-wave-scaling/scripts/scale_attack_wave_modifier_inputs.py"
        run_test_process([sys.executable, str(script), str(self.after), "--apply", "--backup",
                        str(self.before)], check=True, capture_output=True)
        old, new = wave.verify(self.before, self.after)
        self.assertEqual(len(old), 12)
        self.assertEqual(sorted(v for k, v in new.items() if k.endswith("/expert")), [6, 6, 9])
        with redirect_stdout(StringIO()):
            self.assertEqual(sc2.main(["check", "--rule", "wave.scaling", "--baseline",
                                       str(self.before), "--target", str(self.after)]), 0)
        valid = self.after.read_text(encoding="utf-8")
        for old_text, replacement in [("<Value>6", "<Value>5"), ("A166DBF3", "24D9A2D7"),
                                      ("1, 3, 4, 6", "1, 3, 4, 7"), (wave.MARKER, ""),
                                      ("<TriggerData>", '<TriggerData Extra="change">')]:
            self.assertIn(old_text, valid)
            self.after.write_text(valid.replace(old_text, replacement, 1), encoding="utf-8")
            with self.assertRaises(ValueError):
                wave.verify(self.before, self.after)

    def test_select_one_library(self):
        other = b'<Library Id="Elsewhere"><Element Type="Trigger" Id="ABCDEF12"/>' \
                b'<Element Type="Param" Id="ABCDEF12"/><Parameter Type="Param" Id="ABCDEF12"/></Library>'
        raw = COLLISION.replace(b"</TriggerData>", other + b"</TriggerData>")
        with self.assertRaises(ValueError):
            ids.repair(raw, ["ABCDEF12"])
        candidate, changes, remaining = ids.repair(raw, ["ABCDEF12"], "Elsewhere")
        self.assertEqual(len(changes), 1)
        self.assertEqual(remaining, [("", "ABCDEF12")])
        self.assertIn(b"Id='ABCDEF12' Type='Param'", candidate)

    def test_shared_and_dangling_bindings(self):
        for broken in (gui().replace('<Parameter Type="Param" Id="00000003"/>',
                                     '<Parameter Type="Param" Id="99999999"/>'),
                       gui().replace("</TriggerData>", '<Parameter Type="Param" Id="00000003"/></TriggerData>')):
            with self.assertRaises(ValueError):
                wave.quantities(ET.fromstring(broken))

    def test_no_vacuous_success(self):
        for payload in ("", "<ScriptCode>// lib67AA1763_gf_AttackWaveModifier(1)</ScriptCode>",
                        "<ScriptCode>lib67AA1763_gf_AttackWaveModifier(variable)</ScriptCode>"):
            self.before.write_text(f"<TriggerData>{payload}</TriggerData>")
            self.after.write_text(f"<TriggerData>{payload}<!-- {wave.MARKER} --></TriggerData>")
            with self.assertRaises(ValueError):
                wave.verify(self.before, self.after)

    def test_rule_registry(self):
        rows, _ = sc2.inspect(sc2.parser().parse_args(["rules"]))
        for row in rows:
            checker = row["checker"]
            if checker in sc2.COMMANDS:
                self.assertTrue((TOOLS / sc2.COMMANDS[checker]).is_file())
            elif checker:
                sc2.parser().parse_args(row["invocation"].split())
            else:
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    sc2.main(["check", "--rule", row["id"]])
