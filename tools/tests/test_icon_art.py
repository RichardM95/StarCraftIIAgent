"""Offline checks for the packaged icon artwork helpers."""
import hashlib
import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills/sc2-icon-art/scripts"
sys.path.insert(0, str(SCRIPTS))
import icon_references as refs
from check_dxt5_icon import check_icon

try:
    from PIL import Image
    from export_button import pack
except ModuleNotFoundError as exc:
    if exc.name != "PIL":
        raise
    Image = None


class ReferenceTests(unittest.TestCase):
    def test_score_and_provided(self):
        hits = list(refs.search("purifier", "ability", "SHIELD"))
        self.assertIn("Purifier-018", {row["id"] for row in hits})
        self.assertTrue(all("SCORE" in row["source_status"] for row in hits))
        self.assertTrue(all("SCORE" not in r["source_status"] for r in refs.search("Provided")))
        self.assertEqual(list(refs.search(query="Purifier-018")), [hits[-1]])

    def test_inventory_integrity(self):
        entries = list(refs.search())
        resolved = list(refs.resolve([row["id"] for row in entries]))
        self.assertEqual(len(resolved), len(entries))
        for (_, path), row in zip(resolved, entries):
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), row["sha256"])


@unittest.skipUnless(Image and int(Image.__version__.split('.')[0]) >= 12, "Pillow 12 DDS encoder")
class IconTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "icon.dds"
        self.art = Image.new("RGBA", (64, 64), "#408060")

    def test_export_profiles_and_mask(self):
        for size, margin in [(76, 6), (152, 12), (128, 10), (90, 7)]:
            with self.subTest(size=size):
                self.file.write_bytes(pack(self.art, size, margin))
                edges = check_icon(self.file, size=size, margin=margin)
                self.assertEqual(edges, (margin,) * 4)
                with self.assertRaisesRegex(ValueError, "pure white"):
                    check_icon(self.file, size=size, white_rgb=True)
                self.file.write_bytes(pack(self.art, size, margin, white_rgb=True))
                check_icon(self.file, size=size, margin=margin, white_rgb=True)

    def test_existing_padding_and_board(self):
        padded = Image.new("RGBA", (76, 76))
        padded.paste(self.art, (6, 6))
        self.file.write_bytes(pack(padded, 76, 6, (6, 6, 64)))
        self.assertEqual(check_icon(self.file, size=76, margin=6), (6,) * 4)
        items = ["Purifier-018", str(self.file)]
        named = refs.compare(items, 48, False)
        blind = refs.compare(items, 48, True)
        self.assertNotEqual(named.tobytes(), blind.tobytes())
        self.assertEqual(named.crop((0, 50, *named.size)).tobytes(),
                         blind.crop((0, 50, *blind.size)).tobytes())

    def test_reject_bad_header_margin_and_empty(self):
        data = pack(self.art, 76, 5)
        for payload, reason in [(data, "transparent"), (data[:-1], "payload"),
                                (pack(Image.new("RGBA", (64, 64)), 76, 6), "empty")]:
            self.file.write_bytes(payload)
            with self.assertRaisesRegex(ValueError, reason):
                check_icon(self.file, size=76, margin=6)
        struct.pack_into("<I", data, 20, 316)
        self.file.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "linear size"):
            check_icon(self.file, size=76)

    def test_original_128_opaque_api(self):
        raw = io.BytesIO()
        self.art.resize((128, 128)).save(raw, format="DDS", pixel_format="DXT5")
        data = bytearray(raw.getvalue())
        struct.pack_into("<I", data, 20, 16384)
        self.file.write_bytes(data)
        check_icon(self.file, True)
        self.file.write_bytes(pack(self.art, 128, 10))
        with self.assertRaisesRegex(ValueError, "opaque"):
            check_icon(self.file, True)
