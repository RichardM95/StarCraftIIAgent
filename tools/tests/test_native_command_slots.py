"""State-aware collision tests using the same Catalog reader as the CLI."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sc2_command_cards import audit_component


class NativeCommandSlots(unittest.TestCase):
    def run_cards(self, *, slot="4", cancel_class="EffectTarget", merging="1",
                  restricted="Restricted", gate="", burrow_face="BurrowDown",
                  card_face="BurrowMove"):
        definitions = [
            ("Attack", "Execute", "Attack"), ("Move", "AcquireMove", "AcquireMove"),
            ("Queue", "CancelLast", "Cancel"), ("Buildable", "Cancel", "CancelBuilding"),
            ("Rally", "Rally1", "Rally"), ("Merge", "SelectedUnits", "AWrp"),
            (cancel_class, "Cancel", "Cancel"), ("EffectTarget", "Cancel", "Cancel"),
            ("Morph", "Execute", card_face),
        ]
        abilities = []
        for i, (kind, command, face) in enumerate(definitions):
            extra = f'<Flags index="ShowWhileMerging" value="{merging}"/>' if i == 4 else ""
            state = f' State="{restricted}"' if i == 5 else ""
            abilities.append(f'<CAbil{kind} id="A{i}">{extra}<CmdButtonArray index="{command}" '
                             f'DefaultButtonFace="{burrow_face if i == 8 else face}"{state}/></CAbil{kind}>')
        units = {}
        for name, indices in (("Attack", [0, 1]), ("Queue", [2, 3]), ("Merge", [4, 5]),
                              ("Cast", [6, 7, 8]), ("Reverse", [8, 6])):
            mounts = "".join(f'<AbilArray Link="A{i}"/>' for i in indices)
            buttons = "".join(
                f'<LayoutButtons Face="{definitions[i][2]}" Type="AbilCmd" AbilCmd="A{i},{definitions[i][1]}" '
                f'Row="{0 if name == "Attack" else 2}" Column="{slot}" {gate}/>' for i in indices)
            units[name] = f'<CUnit id="{name}">{mounts}<CardLayouts index="0">{buttons}</CardLayouts></CUnit>'
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "Cards.SC2Mod"
            data = root / "Base.SC2Data/GameData"
            data.mkdir(parents=True)
            (root / "ComponentList.SC2Components").write_text(
                '<Components><DataComponent Type="info">DocumentInfo</DataComponent></Components>')
            (root / "DocumentInfo").write_text("<DocInfo><Dependencies/></DocInfo>")
            (data / "UnitData.xml").write_text("<Catalog>" + "".join(units.values()) + "</Catalog>")
            (data / "AbilData.xml").write_text("<Catalog>" + "".join(abilities) + "</Catalog>")
            report = audit_component(root, list(units), root.parent)
        self.assertTrue(report["dependencies_complete"])
        return {u["unit"]: [(c["status"], c["reason"]) for c in u["collisions"]] for u in report["units"]}

    def test_native_pairs_and_priority(self):
        rows = self.run_cards()
        self.assertEqual(rows["Attack"], [("intentional_overlap", "attack_and_acquire_move")])
        self.assertEqual(rows["Queue"], [("intentional_overlap", "queue_and_construction_cancel")])
        self.assertEqual(rows["Merge"], [("needs_runtime", "progress_rally_during_merge")])
        priority = ("needs_runtime", "cast_cancel_and_burrow_priority")
        self.assertEqual(rows["Cast"], [("needs_runtime", "competing_active_cast_cancels"), priority, priority])
        self.assertEqual(rows["Reverse"], [priority])

    def test_matching_icons_alone_do_not_exempt_conflicts(self):
        rows = self.run_cards(slot="3")
        self.assertTrue(all(status == "confirmed_conflict" for pairs in rows.values() for status, _ in pairs))
        for kwargs in (dict(merging="0"), dict(restricted="Available")):
            self.assertEqual(self.run_cards(**kwargs)["Merge"][0][0], "confirmed_conflict")
        self.assertEqual(self.run_cards(cancel_class="EffectInstant")["Cast"][0][0], "confirmed_conflict")
        self.assertEqual(self.run_cards(burrow_face="Other")["Reverse"][0][0], "confirmed_conflict")

    def test_morph_cancel_shares_burrow_only_on_the_native_slot(self):
        for face in ("BurrowDown", "BurrowUp"):
            args = dict(cancel_class="Morph", burrow_face=face, card_face=face)
            rows = self.run_cards(**args)
            self.assertEqual(rows["Reverse"], [("intentional_overlap", "morph_cancel_and_burrow")])
            self.assertIn(("intentional_overlap", "morph_cancel_and_burrow"), rows["Cast"])
            self.assertEqual(self.run_cards(slot="3", **args)["Reverse"][0][0], "confirmed_conflict")
        self.assertEqual(self.run_cards(cancel_class="Morph", burrow_face="Other")
                         ["Reverse"][0][0], "confirmed_conflict")

    def test_unresolved_show_keeps_evidence_gap(self):
        rows = self.run_cards(gate='Requirements="Unknown"')
        self.assertEqual(rows["Attack"], [("needs_runtime", "insufficient_visibility_evidence")])
