"""Source release regression cases adapted from Tang-Tian-dev PR #1."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release


class SourceRelease(unittest.TestCase):
    def test_snapshot_does_not_ship_local_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                subprocess.run(["git", "-C", directory, *args], check=True, capture_output=True)
            git("init")
            (root / ".gitignore").write_text(".runtime/\n")
            source = root / "demo.txt"
            source.write_text("original")
            git("add", ".gitignore", "demo.txt")
            git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-m", "sample")
            source.write_text("dirty")
            (root / "private.txt").write_text("private")
            commit, files, dest = release.plan(root)
            archive = release.write_artifacts(root, commit, files, dest)
            with zipfile.ZipFile(archive) as bundle:
                self.assertEqual(bundle.read("demo.txt"), b"original")
                self.assertNotIn("private.txt", bundle.namelist())
                self.assertEqual(json.loads(bundle.read(release.RELEASE_JSON))["commit"], commit)
            manifest = json.loads((dest/"manifest.json").read_bytes())
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), manifest["sha256"])
            with self.assertRaises(release.ReleaseError):
                release.plan(root)

    def test_machine_files_and_tags(self):
        for invalid in ("..", ".", "", "a."):
            with self.assertRaises(release.ReleaseError):
                release.normalize_tag(invalid)
        for invalid in ("agent-config.json", "subdir/.env.local"):
            with self.assertRaises(release.ReleaseError):
                release._refuse_machine_files([invalid])
