"""Workspace recovery must not depend on the checkout used by the host."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sc2_environment as env
from sc2_integration_runtime import venv_base


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = root = Path(folder.name).resolve()
        self.site = root / "mcp/.venv/Lib/site-packages"
        self.site.mkdir(parents=True)
        context = patch.multiple(env, ROOT=root, STATE=root / "state", SITE=self.site, MCP=root / "mcp")
        context.start()
        self.addCleanup(context.stop)

    def test_replacement_rollback(self):
        previous = self.root / "generated"
        previous.mkdir()
        (previous / "old").write_text("ok")
        def fail():
            previous.mkdir()
            raise ValueError("failed probe")
        with self.assertRaisesRegex(ValueError, "failed probe"):
            env.replace_generated([previous], fail)
        self.assertEqual((previous / "old").read_text(), "ok")

    def test_binding_and_rollback(self):
        path = self.site / "__editable__.sc2_editor_mcp-0.5.1.pth"
        path.write_bytes(b"C:/old/mcp/src\n")
        previous = path.stat().st_mtime_ns
        with patch.object(env, "check_python", side_effect=ValueError("incomplete")):
            with self.assertRaises(ValueError):
                env.rebind()
        self.assertEqual(path.read_bytes(), b"C:/old/mcp/src\n")
        self.assertEqual(previous, path.stat().st_mtime_ns)
        with patch.object(env, "check_python", return_value=True):
            self.assertTrue(env.rebind())
        self.assertEqual((self.site / path.read_text().strip()).resolve(), self.root / "mcp/src")
        self.assertNotIn(str(self.root), path.read_text())

    @unittest.skipUnless(os.name == "nt", "Windows delete sharing")
    def test_rollback_after_windows_handle_release(self):
        path = self.site / "__editable__.sc2_editor_mcp-1.pth"
        original = b"C:/previous/src\r\n"
        path.write_bytes(original)
        stamp = path.stat().st_mtime_ns
        holders = []

        def fail():
            handle = path.open("rb")
            self.addCleanup(handle.close)
            holders.append(handle)
            raise ValueError("probe failed")

        def release(delay):
            if holders:
                holders[0].close()

        with patch.object(env, "check_python", side_effect=fail), patch.object(env.time, "sleep", release):
            with self.assertRaisesRegex(ValueError, "probe failed"):
                env.rebind()
        self.assertTrue(holders[0].closed)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(path.stat().st_mtime_ns, stamp)
        self.assertEqual(list(self.site.iterdir()), [path])

    def test_persistent_lock_keeps_original_without_reinstall(self):
        path = self.site / "__editable__.sc2_editor_mcp-1.pth"
        path.write_bytes(b"C:/old/src\n")
        stamp = path.stat().st_mtime_ns
        denied = PermissionError("locked")
        denied.winerror = 32
        replace = os.replace

        def locked(src, dst):
            if Path(src).suffix == ".bak":
                raise denied
            return replace(src, dst)

        with patch.object(env, "has_python", return_value=True), patch.object(env, "install_python") as install, \
             patch.object(env, "check_python", side_effect=ValueError("bad probe")), \
             patch.object(os, "replace", locked), patch.object(env.time, "sleep") as delay:
            with self.assertRaisesRegex(RuntimeError, "bad probe") as caught:
                env.ensure_python(None)
            install.assert_not_called()
            self.assertEqual(delay.call_count, 7)
        backup, = self.site.glob("*.bak")
        self.assertIn(str(backup), str(caught.exception))
        self.assertEqual(backup.read_bytes(), b"C:/old/src\n")
        self.assertEqual(backup.stat().st_mtime_ns, stamp)

    def test_write_failure_cleans_stage_without_retry(self):
        path = self.site / "state"
        path.write_bytes(b"old")
        with patch.object(os, "fsync", side_effect=OSError("disk full")), patch.object(env.time, "sleep") as delay:
            with self.assertRaisesRegex(OSError, "disk full"):
                env.atomic(path, b"new")
            delay.assert_not_called()
        self.assertEqual(path.read_bytes(), b"old")
        self.assertEqual(list(self.site.iterdir()), [path])

    def test_locked_config_does_not_trigger_rebuild(self):
        denied = PermissionError("locked")
        denied.winerror = 33
        with patch.object(env, "VENV", self.root), patch.object(env, "PYTHON", Path(sys.executable)), \
             patch.object(Path, "read_text", side_effect=denied), patch.object(env.time, "sleep") as delay, \
             patch.object(env, "install_python") as install:
            with self.assertRaises(PermissionError):
                env.ensure_python(None)
            self.assertEqual(delay.call_count, 7)
            install.assert_not_called()

    def test_rollback_continues_past_locked_directory(self):
        first, second = self.root / "first", self.root / "second"
        first.mkdir()
        second.mkdir()
        rename = os.rename

        def locked(src, dst):
            if Path(dst) == second:
                raise PermissionError("locked")
            return rename(src, dst)

        def fail():
            raise ValueError("bad build")

        with patch.object(os, "rename", locked):
            with self.assertRaisesRegex(RuntimeError, "bad build"):
                env.replace_generated([first, second], fail)
        self.assertTrue(first.is_dir())
        self.assertEqual(len(list(env.STATE.glob("recovery/*/second"))), 1)

    def test_base_interpreter_follows_venv(self):
        (self.root / "pyvenv.cfg").write_text("home = " + str(self.root), encoding="utf8")
        self.assertIsNone(venv_base(self.root))
        (self.root / "python.exe").touch()
        self.assertEqual(venv_base(self.root), str(self.root / "python.exe"))

    def test_missing_native_read_only_and_wrong_hash(self):
        path = self.root / "test.dll"
        with patch.object(env.subprocess, "check_output", return_value=b"wrong") as git:
            with self.assertRaises(FileNotFoundError):
                env.native(path, "unknown", False)
            git.assert_not_called()
            with self.assertRaises(ValueError):
                env.native(path, "unknown", True)
            self.assertFalse(path.exists())
            path.write_bytes(b"local")
            with self.assertRaises(ValueError):
                env.native(path, "unknown", True)
            self.assertEqual(path.read_bytes(), b"local")
            git.assert_called_once()

    def test_no_escape(self):
        with self.assertRaises(ValueError):
            env.local(self.root / ".." / "other")

    def test_official_recovery_never_replaces_unowned_cache(self):
        install = self.root / "game"
        target = install / "Mods/Test.SC2Mod"
        target.mkdir(parents=True)
        (install / ".build.info").touch()
        cache = self.root / "snapshot"
        cache.mkdir()
        args = env.options().parse_args(["--target", str(target), "--repair"])
        with patch("sc2_official.default_cache", return_value=cache), patch.object(env, "run") as run:
            with self.assertRaisesRegex(ValueError, "incomplete"):
                env.official(args)
            run.assert_not_called()

    def test_auto_repair_opt_out(self):
        with patch.dict(os.environ, SC2_AGENT_AUTO_REPAIR="0"), patch.object(env, "execute") as run:
            self.assertIsNone(env.ensure_start())
            run.assert_not_called()

    def test_read_only_takes_no_lock(self):
        with patch.object(env, "process_lock", side_effect=AssertionError), patch.object(env, "inspect"):
            env.execute(env.options().parse_args([]))

    def test_offline_flag(self):
        with patch.dict(os.environ, SC2_AGENT_OFFLINE="1", SC2_AGENT_WHEELHOUSE="wheels"):
            args = env.options().parse_args(["--repair"])
        self.assertTrue(args.offline)
        self.assertEqual(args.wheelhouse, "wheels")

    def test_local_compiler_recovery(self):
        import shutil
        import subprocess
        workspace = Path(__file__).resolve().parents[2]
        with patch.object(sys, "path", [str(workspace / "integrations/sc2-editor-mcp/src"), *sys.path]):
            from sc2_mcp import sc2_compiler_adapter as compiler

        core = self.root / compiler.CORE
        shutil.copytree(workspace / compiler.CORE, core)
        shutil.copyfile((workspace / compiler.CORE).parent / ".gitattributes", core.parent / ".gitattributes")
        check = env.options().parse_args([])
        repair = env.options().parse_args(["--repair", "--offline"])
        expected = env.sc2_compiler(check)
        self.assertEqual(expected["source"], compiler.CORE.as_posix())
        self.assertFalse(env.STATE.exists())
        git = ["git", "-c", "core.autocrlf=false", "-c", "user.name=Test", "-c",
               "user.email=test@example.invalid", "-c", "commit.gpgSign=false"]
        for args in (["init", "-q"], ["add", "integrations"], ["commit", "-qm", "fixture"]):
            subprocess.run([*git, *args], cwd=self.root, check=True, env=dict(os.environ))
        source = core / compiler.PACKAGE / "compiler.py"
        original = source.read_bytes()
        source.write_bytes(b"local modification")
        with self.assertRaisesRegex(ValueError, "modified"):
            env.sc2_compiler(check)
        self.assertEqual(source.read_bytes(), b"local modification")
        self.assertEqual(env.sc2_compiler(repair), expected)
        self.assertEqual(source.read_bytes(), original)
        backup = list((env.STATE / "recovery").glob("*/core/*/compiler.py"))
        self.assertEqual([p.read_bytes() for p in backup], [b"local modification"])
        source.unlink()
        self.assertEqual(env.sc2_compiler(repair), expected)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(env.sc2_compiler(check), expected)
