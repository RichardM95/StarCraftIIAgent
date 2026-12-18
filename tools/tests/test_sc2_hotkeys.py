import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sc2_hotkeys import hotkey_path, review


def button(face, slot, ability="", page="", submenu="", index="0"):
    return dict(face=face, row=slot // 5, column=slot % 5, ability=ability,
                command=ability + "," + face if ability else "",
                type="Submenu" if submenu else "AbilCmd", submenu=submenu,
                card_id=page, card_index=index)


class MenuHotkeys(unittest.TestCase):
    def test_native_key_template_and_override(self):
        path = "Button/Hotkey/"
        self.assertEqual(hotkey_path("SpawnDrone", {"Hotkey": {"value": path + "##id##"}}),
                         path + "SpawnDrone")
        self.assertEqual(hotkey_path("Jump", {"Hotkey": {"value": path + "Alt"}}), path + "Alt")

    def test_guard_submenu(self):
        menu = button("SpawnAspects", 10, submenu="0002")
        pairs = [("SpawnDrone", "KRGGuardTrainDevouring1", "D"),
                 ("PurchaseMinerals", "SpawnEmpress", "E"),
                 ("SummonNaktul", "SpawnChoker", "C")]
        keys = {face: key for first, second, key in pairs for face in (first, second)}
        guard = ["KRGGuardDevouringTrain", "OvermindAspectsTrain"]
        buttons = [menu]
        for i, (first, second, _) in enumerate(pairs):
            buttons.extend([button(first, i, "Root"), button(second, i+5, guard[int(i>0)])])
        unit = dict(unit="TheOvermind", buttons=buttons)
        unresolved = review(unit, keys.get)
        self.assertEqual(len(unresolved["page_unknown"]), 3)
        self.assertFalse(unresolved["same_page_candidates"])
        self.assertFalse(review(unit, keys.get, {"0002": guard})["same_page_candidates"])
        buttons.append(button("AnotherGuard", 12, guard[1]))
        keys["AnotherGuard"] = "d"
        candidates = review(unit, keys.get, {"0002": guard})["same_page_candidates"]
        self.assertEqual([(p["page_id"], p["faces"]) for p in candidates],
                         [("0002", ["KRGGuardTrainDevouring1", "AnotherGuard"])])
        buttons.append(button("AnotherRoot", 8, "Root"))
        keys["AnotherRoot"] = "C"
        candidates = review(unit, keys.get, {"0002": guard})["same_page_candidates"]
        self.assertIn(["SummonNaktul", "AnotherRoot"], [p["faces"] for p in candidates])

    def test_parent_and_two_siblings_reuse_the_same_key(self):
        buttons = [button("A", 0, submenu="0002"), button("B", 1, submenu="0003"),
                   button("C", 2, page="0002", index="1"), button("D", 3, page="0003", index="2")]
        result = review(dict(unit="Example", buttons=buttons), dict(A="Q", B="W", C="Q", D="Q").get)
        self.assertFalse(result["same_page_candidates"])
        self.assertFalse(result["page_unknown"])

    def test_layout_identity_and_same_cell_toggles(self):
        buttons = [button("Pause", 1), button("Resume", 1),
                   button("Other", 2, index="1"), button("Guard", 3, page="0002"),
                   button("Back", 4, page="0003")]
        self.assertEqual(review(dict(unit="Camp", buttons=buttons), lambda f: "E")["same_page_candidates"], [])

    def test_real_card_wins_over_project_hint(self):
        buttons = [button("Open", 0, submenu="0002"), button("A", 1, "Train"),
                   button("B", 2, "Train", page="0002", index="1")]
        result = review(dict(unit="Unit", buttons=buttons), {"A": "V", "B": "V"}.get,
                        {"0002": ["Train"]})
        self.assertFalse(result["same_page_candidates"])
        self.assertFalse(result["missing_layouts"])
