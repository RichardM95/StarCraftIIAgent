"""Workspace lifecycle must never trust copied service state."""
from pathlib import Path
import os
import queue
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sc2_services as services
import sc2_graph_auto as graph
import sc2_compiler_service as compiler


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.scope = "a" * 64
        self.folder = self.root / ".runtime/compiler-service" / self.scope
        self.cmd = ["python", "-B", str(self.root / "tools/sc2_compiler_service.py"), self.scope]

    def test_ownership_requires_exact_workspace_and_scope(self):
        self.assertEqual(services.identity(self.cmd, self.root), ("compiler", self.folder))
        other = self.root.with_name(self.root.name + "-other")
        query = ["python", "-B", str(self.root / "tools/sc2_graph_auto.py"), self.scope[:32], "1"]
        self.assertEqual(services.identity(query, self.root), ("graph", self.root / ".runtime/queries" / query[3]))
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)):
            self.assertEqual(services.identity(query[:-1] + ["0"], self.root)[1],
                             self.root / "StarCraftIIAgent/queries" / query[3])
        adapter = self.root / "integrations/sc2-editor-mcp/src/sc2_mcp/sc2_compiler_adapter.py"
        child = ["python", "-I", "-B", "-S", str(adapter), str(self.root), "resident"]
        self.assertEqual(services.identity(child, self.root), ("compiler-child", None))
        for argv in [self.cmd, query, child]:
            self.assertIsNone(services.identity(argv, other))
            self.assertIsNone(services.identity(argv + ["extra"], self.root))
        self.assertIsNone(services.identity(self.cmd[:-1] + ["../outside"], self.root))
        self.assertIsNone(services.identity(child[:-2] + [str(other), "resident"], self.root))

    def test_status_ignores_copied_endpoints(self):
        self.folder.mkdir(parents=True)
        endpoint = self.folder / "endpoint.json"
        endpoint.write_bytes(b"copied")
        with patch.object(services, "workers", return_value={}), patch.object(services, "control") as send:
            for action in ("status", "stop"):
                self.assertTrue(services.manage(self.root, action, 1)["ok"])
            send.assert_not_called()
        self.assertEqual(endpoint.read_bytes(), b"copied")

    def test_shutdown_waits_for_child_and_reports_timeout(self):
        child = {("compiler-child", None): [Mock(pid=42)]}
        with patch.object(services, "workers", return_value=child):
            result = services.manage(self.root, "stop", 0)
            self.assertFalse(result["ok"])
            self.assertEqual(result["remaining_pids"], [42])
        with patch.object(services, "workers", side_effect=[child, child, {}]):
            self.assertTrue(services.manage(self.root, "stop", 1)["ok"])

    def test_busy_worker_is_never_killed(self):
        proc = Mock(pid=27)
        found = {("compiler", self.folder): [proc]}
        with patch.object(services, "workers", return_value=found), \
                patch.object(services, "control", side_effect=TimeoutError):
            report = services.manage(self.root, "stop", .05)
        self.assertFalse(report["ok"])
        self.assertEqual(report["remaining_pids"], [27])
        proc.kill.assert_not_called()
        proc.terminate.assert_not_called()

    def test_pause_stops_both_launch_paths(self):
        self.folder.mkdir(parents=True)
        services.marker(self.root).touch()
        with patch.object(graph, "ROOT", self.root), patch.object(compiler, "ROOT", self.root), \
                patch.object(graph.subprocess, "Popen") as launch:
            self.assertIsNone(graph._endpoint(self.folder, True))
            self.assertIsNone(compiler.exchange(self.folder, {"op": "compile"}))
            launch.assert_not_called()
        self.assertFalse(services.paused(self.root / "another"))

    def test_idle_recheck_retires_old_generation(self):
        pending = Mock()
        pending.get.side_effect = queue.Empty
        current = Mock(return_value=False)
        with self.assertRaises(queue.Empty):
            services.receive(pending, time.monotonic() + 300, current)
        pending.get.assert_called_once_with(timeout=10)
        current.assert_called_once()

    def test_graph_stop_waits_for_owner_lock(self):
        with patch.object(graph, "settings", side_effect=[(self.root, 1), (self.folder, 1)]), \
                patch.object(graph, "_endpoint", side_effect=[None, {"name": "local"}]), \
                patch.object(graph, "_exchange", return_value={"running": False}), \
                patch.object(graph, "_running", side_effect=[True, False]) as running:
            self.assertEqual(graph.request({"op": "stop"}), {"running": False})
        self.assertEqual(running.call_count, 2)
        running.assert_called_with(self.folder)
