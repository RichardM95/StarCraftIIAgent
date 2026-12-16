from __future__ import annotations

import os
os.environ["SC2AGENT_UI_LANGUAGE"] = "en"

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import release


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    return result.stdout


@unittest.skipUnless(shutil.which("git"), "git is required")
class ReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="sc2-release-test-")
        self.root = Path(self._tmp.name).resolve()
        git(self.root, "init", "-q")
        git(self.root, "config", "user.email", "test@example.com")
        git(self.root, "config", "user.name", "Test")
        git(self.root, "config", "commit.gpgsign", "false")
        (self.root / ".gitignore").write_text("publish/\ndist/\n*.log\n", encoding="utf-8")
        (self.root / "README.md").write_text("hello\n", encoding="utf-8")
        (self.root / "sub").mkdir()
        (self.root / "sub" / "tool.py").write_text("print('hi')\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def commit_all(self) -> None:
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")

    def test_collect_sources_matches_git_distribution(self) -> None:
        (self.root / "publish").mkdir()
        (self.root / "publish" / "old.txt").write_text("out\n", encoding="utf-8")
        (self.root / "debug.log").write_text("log\n", encoding="utf-8")
        (self.root / "dist").mkdir()
        (self.root / "dist" / "out.txt").write_text("out\n", encoding="utf-8")
        self.assertEqual(release.collect_sources(self.root),
                         [".gitignore", "README.md", "sub/tool.py"])

    def test_machine_specific_files_are_refused(self) -> None:
        (self.root / "agent-config.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(release.ReleaseError) as caught:
            release.collect_sources(self.root)
        self.assertIn("agent-config.json", str(caught.exception))
        (self.root / "agent-config.json").unlink()
        (self.root / ".env").write_text("SECRET=1\n", encoding="utf-8")
        with self.assertRaises(release.ReleaseError):
            release.collect_sources(self.root)
        (self.root / ".env").unlink()
        (self.root / ".env.example").write_text("SECRET=\n", encoding="utf-8")
        self.assertIn(".env.example", release.collect_sources(self.root))

    def test_output_directory_must_be_ignored_and_inside(self) -> None:
        self.assertEqual(release.resolve_output(self.root, "publish/release"),
                         self.root / "publish" / "release")
        self.assertEqual(release.resolve_output(self.root, "dist/out"), self.root / "dist" / "out")
        with self.assertRaises(release.ReleaseError):
            release.resolve_output(self.root, "not-ignored")
        with self.assertRaises(release.ReleaseError):
            release.resolve_output(self.root, self.root.parent / "outside")

    def test_not_a_git_work_tree_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sc2-release-plain-") as plain:
            with self.assertRaises(release.ReleaseError):
                release.plan(Path(plain), "publish/release", "v1")

    def test_apply_writes_archive_manifest_and_skills(self) -> None:
        (self.root / "DataEditorXML").mkdir()
        (self.root / "DataEditorXML" / "a.xml").write_text("<Catalog/>", encoding="utf-8")
        (self.root / "skills" / "flat").mkdir(parents=True)
        (self.root / "skills" / "flat" / "SKILL.md").write_text("---\nname: flat\n---\n", encoding="utf-8")
        (self.root / "skills" / "galaxy" / "nested").mkdir(parents=True)
        (self.root / "skills" / "galaxy" / "nested" / "SKILL.md").write_text("---\nname: nested\n---\n",
                                                                              encoding="utf-8")
        self.commit_all()

        build = release.plan(self.root, "publish/release", "v1")
        self.assertEqual(build["tag"], "v1")
        self.assertEqual(build["archive"], self.root / "publish" / "release" / "v1" / "StarCraftIIAgent-v1.zip")
        manifest = release.write_artifacts(build)

        self.assertTrue(build["archive"].is_file())
        self.assertTrue(build["manifest"].is_file())
        self.assertEqual(manifest["artifact"]["file"], build["archive"].name)
        self.assertEqual(manifest["artifact"]["file_count"], len(manifest["files"]))
        self.assertEqual(manifest["artifact"]["sha256"], release.sha256_file(build["archive"]))
        self.assertIn("DataEditorXML/a.xml", manifest["files"])
        self.assertFalse(manifest["dirty"])
        self.assertEqual(manifest["files"]["README.md"],
                         release.sha256_file(self.root / "README.md"))
        self.assertEqual(manifest["skills"], [
            {"name": "flat", "source": "skills/flat/SKILL.md", "group": None},
            {"name": "nested", "source": "skills/galaxy/nested/SKILL.md", "group": "galaxy"},
        ])

        with zipfile.ZipFile(build["archive"]) as archive:
            names = archive.namelist()
            self.assertIn("DataEditorXML/a.xml", names)
            self.assertIn(release.RELEASE_JSON, names)
            for info in archive.infolist():
                self.assertEqual(info.date_time, release.FIXED_TIME)
            embedded = json.loads(archive.read(release.RELEASE_JSON).decode("utf-8"))
            self.assertEqual(embedded["tag"], "v1")
            self.assertEqual(len(embedded["skills"]), 2)

    def test_default_tag_tracks_commit_and_dirty_state(self) -> None:
        self.commit_all()
        clean = release.plan(self.root, "publish/release", None)["tag"]
        self.assertTrue(clean and not clean.endswith("-dirty"))
        (self.root / "README.md").write_text("changed\n", encoding="utf-8")
        dirty = release.plan(self.root, "publish/release", None)["tag"]
        self.assertTrue(dirty.endswith("-dirty"))

    def test_main_previews_by_default_and_writes_with_apply(self) -> None:
        self.commit_all()
        with mock.patch.object(release, "ROOT", self.root):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(release.main(["--tag", "v1"]), 0)
            self.assertIn("Preview only", output.getvalue())
            self.assertFalse((self.root / "publish").exists())

            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(release.main(["--tag", "v1", "--apply"]), 0)
            self.assertIn("Wrote", output.getvalue())
            self.assertTrue((self.root / "publish" / "release" / "v1" / "StarCraftIIAgent-v1.zip").is_file())

    def test_verify_reports_failed_check(self) -> None:
        self.commit_all()
        build = release.plan(self.root, "publish/release", "v1")
        release.write_artifacts(build)
        failed = SimpleNamespace(returncode=1, stdout="", stderr="boom detail\n")
        with mock.patch.object(release.subprocess, "run", return_value=failed):
            with self.assertRaises(release.ReleaseError) as caught:
                release.verify_archive(build["archive"], "en")
        self.assertIn("boom detail", str(caught.exception))

    def test_help_lists_the_git_ignored_default(self) -> None:
        result = subprocess.run([sys.executable, str(TOOLS_DIR / "release.py"), "--ui-language", "en", "--help"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("publish/release", result.stdout)


if __name__ == "__main__":
    unittest.main()
