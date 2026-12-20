"""Unit tests for tools/audit-skill-frontmatter.py (frontmatter, routing, and size checks)."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ["SC2AGENT_UI_LANGUAGE"] = "en"
TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("skill_frontmatter", TOOLS / "audit-skill-frontmatter.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def _write_skill(root: Path, rel_dir: str, name: str, desc: str, body: str = "# Body\n") -> Path:
    path = root / rel_dir / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: {desc}\n---\n\n{body}", encoding="utf-8")
    return path


class SkillFrontmatterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_valid_and_invalid_frontmatter(self):
        ok = _write_skill(self.root, "demo-skill", "demo-skill", "Valid single-line description.")
        self.assertEqual(audit.validate_skill(ok, self.root), [])

        mismatch = _write_skill(self.root, "wrong-dir", "other-name", "Desc.")
        self.assertTrue(any("does not match directory name" in f for f in audit.validate_skill(mismatch, self.root)))

        multiline = _write_skill(self.root, "multi-desc", "multi-desc", ">\n  folded")
        self.assertTrue(any("multi-line YAML scalar" in f for f in audit.validate_skill(multiline, self.root)))

        empty_body = _write_skill(self.root, "empty-body", "empty-body", "Desc.", body="")
        self.assertTrue(any("empty body" in f for f in audit.validate_skill(empty_body, self.root)))

    def test_routing_reachability_detects_orphans_and_follows_sub_routers(self):
        _write_skill(
            self.root,
            "sc2-project-entry",
            "sc2-project-entry",
            "Entry router.",
            body="See references/task-routing.md\n",
        )
        routing = self.root / "sc2-project-entry/references/task-routing.md"
        routing.parent.mkdir(parents=True, exist_ok=True)
        routing.write_text("| Task | [router-a](../../router-a/SKILL.md) |\n", encoding="utf-8")

        _write_skill(self.root, "router-a", "router-a", "Sub-router.", body="Loads `leaf-b`.\n")
        _write_skill(self.root, "sub/leaf-b", "leaf-b", "Leaf skill.", body="Leaf details.\n")

        files = audit.find_skill_files(self.root)
        self.assertEqual(audit.check_routing(self.root, files), [])

        _write_skill(self.root, "orphan-c", "orphan-c", "Unrouted skill.", body="Isolated.\n")
        files = audit.find_skill_files(self.root)
        issues = audit.check_routing(self.root, files)
        self.assertEqual(len(issues), 1)
        self.assertIn("orphan-c", issues[0])

    def test_size_warnings_and_max_bytes_enforcement(self):
        small = _write_skill(self.root, "small-skill", "small-skill", "Small.", body="short\n")
        large = _write_skill(self.root, "large-skill", "large-skill", "Large.", body="x" * 2000 + "\n")
        files = [small, large]

        failures, warnings = audit.check_sizes(files, self.root, warn_bytes=1000, max_bytes=0)
        self.assertEqual(failures, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("large-skill", warnings[0])

        failures, warnings = audit.check_sizes(files, self.root, warn_bytes=1000, max_bytes=1500)
        self.assertEqual(len(failures), 1)
        self.assertIn("large-skill", failures[0])
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
