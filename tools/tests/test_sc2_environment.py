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
        import hashlib
        import zipfile
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] /
                                             "integrations/sc2-editor-mcp/src"), *sys.path]):
            from sc2_mcp import sc2_compiler_adapter as compiler

        source = self.root / "迁移 package.zip"
        name = compiler.PACKAGE + "/__init__.py"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr(f"GalaxyScriptCompiler-{compiler.REVISION}/{name}", b"")
        archive_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        digest = hashlib.sha256(name.encode() + bytes(1) + hashlib.sha256(b"").digest()).hexdigest()
        core = env.STATE / compiler.NAME
        cache = core.with_suffix(".zip")
        check = env.options().parse_args([])
        repair = env.options().parse_args(["--repair", "--offline"])
        with patch.multiple(compiler, ARCHIVE_HASH=archive_hash, CORE_HASH=digest), patch.dict(
                os.environ, SC2_AGENT_COMPILER_ARCHIVE=source.name):
            with self.assertRaisesRegex(ValueError, "compiler-archive"):
                env.sc2_compiler(check)
            self.assertFalse(env.STATE.exists())
            legacy = env.STATE / compiler.LEGACY_ARCHIVE
            env.STATE.mkdir()
            legacy.write_bytes(source.read_bytes())
            with patch.dict(os.environ, SC2_AGENT_COMPILER_ARCHIVE=""):
                with self.assertRaisesRegex(ValueError, "compiler-archive"):
                    env.sc2_compiler(check)
                self.assertFalse(cache.exists())
                expected = env.sc2_compiler(repair)
            self.assertEqual(expected["compiler"], "SC2Compiler")
            self.assertEqual(expected["archive"], cache.relative_to(self.root).as_posix())
            self.assertEqual(legacy.read_bytes(), source.read_bytes())
            self.assertEqual(cache.read_bytes(), legacy.read_bytes())
            self.assertEqual(env.sc2_compiler(check), expected)
            (core / name).write_bytes(b"broken")
            cache.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "digest"):
                env.sc2_compiler(check)
            bad = self.root / "bad.zip"
            bad.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "digest"):
                env.sc2_compiler(env.options().parse_args(["--repair", "--compiler-archive", bad.name]))
            self.assertEqual(cache.read_bytes(), b"corrupt")
            self.assertEqual((core / name).read_bytes(), b"broken")
            self.assertEqual(env.sc2_compiler(repair), expected)
            self.assertEqual((core / name).read_bytes(), b"")
            self.assertTrue(any(p.read_bytes() == b"corrupt" for p in
                                (env.STATE / "recovery").glob("*/" + cache.name)))
            source.unlink()
            (core / compiler.PACKAGE / "__pycache__").mkdir()
            with self.assertRaisesRegex(ValueError, "unexpected"):
                env.sc2_compiler(check)
            self.assertEqual(env.sc2_compiler(repair), expected)
            self.assertEqual(env.sc2_compiler(check), expected)
