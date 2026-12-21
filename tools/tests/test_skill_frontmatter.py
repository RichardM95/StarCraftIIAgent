"""Unit tests for tools/audit-skill-frontmatter.py (frontmatter, routing, and size checks)."""
import importlib.util
import json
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

    def test_registry_consistency_checks_workflows_topics_routes_and_skill_merge(self):
        skills = self.root / "skills"
        integ = self.root / "integrations"
        integ.mkdir(parents=True)
        _write_skill(skills, "sc2-project-entry", "sc2-project-entry", "Entry.", body="Routes to `sc2-catalog-xml`.\n")
        _write_skill(skills, "sc2-catalog-xml", "sc2-catalog-xml", "Catalog.", body="Links `sc2data-demo`.\n")
        topic_idx = skills / "sc2data/sc2data-demo/index.md"
        topic_idx.parent.mkdir(parents=True)
        topic_idx.write_text("# Demo topic\n", encoding="utf-8")
        topic_ref = skills / "sc2data/sc2data-demo/references/ref.md"
        topic_ref.parent.mkdir(parents=True)
        topic_ref.write_text("# Ref\n", encoding="utf-8")

        cap = {
            "workflows": {
                "sc2-project-entry": "skills/sc2-project-entry/SKILL.md",
                "sc2-catalog-xml": "skills/sc2-catalog-xml/SKILL.md",
            },
            "topics": {
                "sc2data-demo": {
                    "skill": "sc2-catalog-xml",
                    "index": "skills/sc2data/sc2data-demo/index.md",
                    "references": ["skills/sc2data/sc2data-demo/references/ref.md"],
                }
            },
            "routes": [{"id": "demo", "skill": "sc2-catalog-xml", "rule": "catalog.id", "match": ["demo"]}],
        }
        (integ / "CAPABILITIES.json").write_text(json.dumps(cap), encoding="utf-8")
        (integ / "SKILL-MERGE.json").write_text(
            json.dumps({"merged": [{"source_skill": "demo", "canonical_skill": "skills/sc2data/sc2data-demo/index.md"}]}),
            encoding="utf-8",
        )
        files = audit.find_skill_files(skills)
        self.assertEqual(audit.check_registry_consistency(skills, files), [])

        # Introduce missing workflow, broken topic reference, bad route skill, and stale SKILL-MERGE path
        _write_skill(skills, "unregistered-skill", "unregistered-skill", "Extra.", body="Extra.\n")
        cap["topics"]["sc2data-demo"]["references"].append("skills/sc2data/sc2data-demo/references/missing.md")
        cap["routes"].append({"id": "bad", "skill": "ghost-skill", "rule": "x", "match": ["bad"]})
        (integ / "CAPABILITIES.json").write_text(json.dumps(cap), encoding="utf-8")
        (integ / "SKILL-MERGE.json").write_text(
            json.dumps({"merged": [{"source_skill": "demo", "canonical_skill": "skills/sc2data/sc2data-demo/SKILL.md"}]}),
            encoding="utf-8",
        )
        files = audit.find_skill_files(skills)
        issues = audit.check_registry_consistency(skills, files)
        self.assertTrue(any("unregistered-skill" in i for i in issues), issues)
        self.assertTrue(any("missing reference" in i for i in issues), issues)
        self.assertTrue(any("ghost-skill" in i for i in issues), issues)
        self.assertTrue(any("SKILL-MERGE.json" in i for i in issues), issues)


if __name__ == "__main__":
    unittest.main()
