import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime_audit import cleanup, fingerprint, duplicate_components
from sc2_ledger import records


class Maintenance(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "tools/__pycache__/demo.cpython-312.pyc"
        self.path.parent.mkdir(parents=True)
        (self.root / "tools/demo.py").write_text("pass")
        self.path.write_bytes(b"old")
        os.utime(self.path, (1000000000, 1000000000))
        self.row = fingerprint(self.root, self.path)
        self.manifest = self.root / "preview.json"
        self.manifest.write_text(json.dumps({"candidates": [self.row]}))

    def test_preview_then_apply(self):
        self.assertTrue(cleanup(self.root, self.manifest, False)["accepted"])
        self.assertTrue(self.path.exists())
        self.assertTrue(cleanup(self.root, self.manifest, True)["accepted"])
        self.assertFalse(self.path.exists())

    def test_changed_and_outside_scope(self):
        self.path.write_bytes(b"new")
        self.assertTrue(cleanup(self.root, self.manifest, True)["skipped"])
        self.assertTrue(self.path.exists())
        with self.assertRaises(ValueError):
            fingerprint(self.root, self.root / "../outside.pyc")

    def test_issue_hints_optional(self):
        self.manifest.write_text("### ISSUE-1: GUI\n- **Root Cause:** missing event\n- **Pending:** actual game\n")
        self.assertNotIn("cause", records(self.manifest)[0])
        row = records(self.manifest, "gui", hints=True)[0]
        self.assertEqual((row["cause"], row["pending"]), ("missing event", "actual game"))

    def test_matching_size_does_not_prove_identical_maps(self):
        for name, data in [('a', b'old'), ('b', b'new'), ('c', b'old')]:
            folder = self.root / 'artifacts' / (name + '.SC2Map')
            folder.mkdir(parents=True)
            (folder / 'Triggers').write_bytes(data)
        result = duplicate_components(self.root)
        self.assertEqual(result['trees'], 3)
        self.assertEqual(len(result['matches']), 1)
        self.assertEqual(result['matches'][0]['reason'], 'review_references')
