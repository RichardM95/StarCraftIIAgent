"""Synthetic regression fixtures. No project files needed."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/sc2-icon-art/scripts"))
try:
    from PIL import Image
    import icon_references as refs
    import review_icons as review
except ModuleNotFoundError as error:
    if error.name != "PIL":
        raise
    Image = None


@unittest.skipUnless(Image, "Pillow required")
class ReviewTests(unittest.TestCase):
    def test_v3_mask_history_and_small_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            art = Image.new("RGBA", (16, 16), "blue")
            art.putpixel((0, 0), (0, 0, 0, 0))
            art.save(root / "old.png")
            art.putpixel((1, 1), (200, 0, 0, 255))
            art.putpixel((0, 0), (30, 0, 0, 20))
            art.save(root / "new.png")
            art.save(root / "new.dds")
            mask = Image.new("L", art.size)
            mask.putpixel((1, 1), 255)
            mask.save(root / "mask.png")
            row = dict(id="a", original="old.png", composite="new.png", dds="new.dds",
                       edit_mask="mask.png", score="old.png", previous="old.png",
                       production=dict(method="adapt", status="rejected", reason="unit changed"))
            manifest = root / "rows.json"
            manifest.write_text(json.dumps([row]), encoding="utf8")
            out = root / "out"
            self.assertEqual(review.review(manifest, out), 1)
            report = json.loads((out / "report.json").read_text("utf8"))[0]
            self.assertEqual(report["locked"]["bbox"], [0, 0, 1, 1])
            self.assertIn("edge_fraction", report["appearance"]["score"])
            self.assertTrue((out / "style-1.png").is_file())
            self.assertTrue((out / "blind-1.png").is_file())
            mask.putpixel((0, 0), 255)
            mask.save(root / "mask.png")
            self.assertEqual(review.review(manifest, root / "pass"), 0)
            art.save(root / "alias.png")
            sheet = root / "sheet"
            refs.shortlist(sheet, items=[str(root / p) for p in ("alias.png", "old.png")],
                           history=out / "decisions.json")
            data = json.loads((sheet / "sources.json").read_text("utf8"))
            self.assertEqual([r["label"] for r in data["items"]], ["old"])
            self.assertEqual(data["decisions"][0]["reason"], "unit changed")

    def test_pools_and_preference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, color in (("a", "red"), ("b", "blue"), ("c", "blue")):
                Image.new("RGBA", (16, 16), color).save(root / (name+".png"))
            art = refs.read_icon(root / "b.png")
            history = root / "history.json"
            history.write_text(json.dumps([dict(id="b", status="approved", reason="",
                                                fingerprints=[refs.fingerprint(art)])]), encoding="utf8")
            sheet = root / "board"
            refs.shortlist(sheet, groups=["Webby", "Provided"], categories=["upgrade"],
                           races=["zerg"], queries=["carapace", "plating"],
                           items=[str(root / (k+".png")) for k in "abc"], history=history)
            items = json.loads((sheet / "sources.json").read_text("utf8"))["items"]
            self.assertEqual([x["label"] for x in items[:2]], ["b", "a"])
            self.assertGreater(len(items), 2)
            self.assertTrue(all(x["label"].startswith("Webby-") and "zerg" in x["path"]
                                for x in items[2:]))
            self.assertTrue((sheet / "shortlist.png").is_file())
            with self.assertRaises(ValueError):
                refs.shortlist(root / "empty", queries=["____missing____"])
            with self.assertRaises(ValueError):
                review.production({"production": {"method": "adapt"}}, {}, root)

    def setUp(self):
        self.unit = Image.new("RGBA", (4, 4), "white")
        self.unit.putpixel((0, 0), (10, 10, 10, 254))

    def test_changed_channels_and_exception(self):
        candidate = self.unit.copy()
        candidate.putpixel((0, 0), (0, 0, 0, 0))
        candidate.putpixel((1, 1), (255, 255, 255, 254))
        candidate.putpixel((2, 1), (255, 254, 255, 255))
        self.assertEqual(review.fidelity(self.unit, candidate),
                         dict(checked=15, excluded=0, changed=2, bbox=(1, 1, 3, 2)))
        mask = Image.new("L", (4, 4))
        mask.paste(255, (1, 1, 3, 2))
        self.assertEqual(review.fidelity(self.unit, candidate, mask),
                         dict(checked=13, excluded=2, changed=0, bbox=None))

    def test_bad_mask_or_no_evidence(self):
        for mask in (Image.new("L", (4, 4), 255), Image.new("L", (4, 4), 5),
                     Image.new("L", (5, 5)), self.unit):
            with self.assertRaises(ValueError):
                review.fidelity(self.unit, self.unit, mask)
        with self.assertRaises(ValueError):
            review.fidelity(Image.new("RGBA", (4, 4)), self.unit)

    def test_series_pages_reuse_and_unverified_fields(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.unit.save(root / "art.png")
            self.unit.save(root / "art.dds")
            rows = [dict(id=str(i), composite="art.png", dds="art.dds") for i in range(7)]
            rows[0].update(identity="art.png", subject="art.png", effects="art.png")
            xml = root / "data.xml"
            xml.write_text('<Catalog><Icon value="A"/><Icon value="B"/></Catalog>')
            uses = [dict(role="face", xml="data.xml", xpath=x, attr="value", expected="A")
                    for x in ("Icon", "Absent", "Icon[@value='A']")]
            rows[0]["uses"] = uses
            manifest = root / "review.json"
            manifest.write_text(json.dumps(rows))
            output = root / "first"
            self.assertEqual(review.review(manifest, output), 1)
            results = json.loads((output / "report.json").read_text())
            self.assertEqual([u["matched"] for u in results[0]["uses"]], [False, False, True])
            self.assertIsNone(results[1]["fidelity"])
            self.assertEqual(results[1]["duplicates"]["dds"], "0")
            self.assertTrue((output / "layers-2.png").is_file())
            self.assertTrue((output / "series-1.png").is_file())
            with self.assertRaises(FileExistsError):
                review.review(manifest, output)
            rows[0]["uses"] = uses[-1:]
            manifest.write_text(json.dumps(rows))
            self.assertEqual(review.review(manifest, root / "second"), 0)
