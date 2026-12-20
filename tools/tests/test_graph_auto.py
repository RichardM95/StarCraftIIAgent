"""Shared query routing, lifecycle and fallback contracts."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import sc2_graph_auto as auto


class AutoTests(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(no_service=False, db=None, graph=None, allow_stale=False,
                                    official_cache=None, campaigns_dir=None, locale="enUS",
                                    allow_partial_official_cache=False, allow_incomplete_dependencies=False,
                                    command="find", verify_input_hashes=True, no_auto_rebuild=True)

    def test_ineligible_never_starts(self):
        with patch.object(auto, "request") as send:
            for key in ("no_service", "db", "graph", "allow_stale", "official_cache", "campaigns_dir",
                        "allow_partial_official_cache", "allow_incomplete_dependencies"):
                with patch.object(self.args, key, True):
                    self.assertFalse(auto.query(self.args, ["find", "A"], "en"))
            send.assert_not_called()

    def test_preserve_strict_and_fallback(self):
        for response in (None, {"ok": False}):
            with patch.object(auto, "request", return_value=response) as send:
                self.assertFalse(auto.query(self.args, ["--verify-input-hashes", "find", "A"], "en"))
                send.assert_called_once_with(dict(op="query", strict=True, language="en",
                                                  locale="enUS", auto=False, argv=["find", "A"]))

    def test_control_does_not_start_or_create(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "absent"
            with patch.object(auto, "settings", return_value=(state, 3)), patch.object(auto.subprocess, "Popen") as start:
                for op in ("status", "stop"):
                    self.assertIsNone(auto.request(dict(op=op)))
                start.assert_not_called()
                self.assertFalse(state.exists())

    def test_unavailable_ipc(self):
        with patch.object(auto, "settings", return_value=(Path("."), 3)), \
             patch.object(auto, "_endpoint", return_value={"bad": True}):
            self.assertIsNone(auto.request(dict(op="query")))

    def test_disable_and_runtime_isolation(self):
        for option in ({"SC2_GRAPH_SERVICE": "0"}, {"SC2_AGENT_RUNTIME_ROOT": "alternate"}):
            with patch.dict(os.environ, option):
                self.assertIsNone(auto.settings())

    @unittest.skipUnless(os.name == "nt", "Windows process identity")
    def test_identity_changes_even_if_metadata_is_restored(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SC2_GRAPH_SERVICE="1",
                SC2_GRAPH_IDLE_SECONDS="10", SC2_AGENT_RUNTIME_ROOT="", LOCALAPPDATA=tmp):
            root = Path(tmp)
            tools = root / "tools"
            tools.mkdir()
            config = root / "agent-config.json"
            reuse = root / "integrations/sc2-editor-mcp/src/sc2_mcp/graph_reuse.py"
            reuse.parent.mkdir(parents=True)
            files = [config, reuse, tools / "sc2_test.py", tools / "sc2_ui_messages.json"]
            for path in files:
                path.write_bytes(b"0")
            with patch.object(auto, "ROOT", root), patch.object(auto, "TOOLS", tools):
                for path in files:
                    before = auto.settings()
                    stat = path.stat()
                    path.write_bytes(b"1")
                    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                    self.assertNotEqual(before, auto.settings())

    def test_read_only_profile_uses_protected_workspace_endpoint(self):
        locations = [(Path("profile"), 3), (Path("workspace"), 3)]
        with patch.object(auto, "settings", side_effect=locations), \
             patch.object(auto, "_endpoint", side_effect=[PermissionError(), {"name": "token"}]) as endpoint, \
             patch.object(auto, "_exchange", return_value={"ok": True}):
            self.assertTrue(auto.request(dict(op="query"))["ok"])
            endpoint.assert_called_with(Path("workspace"), True, local=True)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_workspace_credential(self):
        key = bytes(range(32))
        encrypted = auto._credential(key)
        self.assertNotIn(key, encrypted)
        self.assertEqual(auto._credential(encrypted, decrypt=True), key)
        with self.assertRaises(OSError):
            auto._credential(encrypted[:-4], decrypt=True)
