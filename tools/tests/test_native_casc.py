"""Native CASC selection and bounded single-file extraction without a game."""
import hashlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import sc2_casc

spec = importlib.util.spec_from_file_location("cache_cli", TOOLS / "sc2-official-cache.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


class NativeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game = self.root / "game"
        self.game.mkdir()
        self.out = self.root / "sample.dds"
        self.options = ["extract", "--sc2-install-dir", str(self.game), "--output", str(self.out),
                        "--asset", "mods/liberty.sc2mod/base.sc2assets/assets/textures/sample.dds"]

    def run_cli(self, options):
        packet = io.StringIO()
        with redirect_stdout(packet):
            rc = cli.main(options)
        return rc, json.loads(packet.getvalue())

    def test_pinned_library_and_override(self):
        path = sc2_casc.native_dll()
        self.assertEqual(sc2_casc.pe_bits(path), 64)
        info = json.loads(path.with_name("provenance.json").read_text("utf8"))
        self.assertEqual(info["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        fake = self.root / "test.dll"
        fake.write_bytes(b"example")
        with patch.object(sc2_casc, "BUNDLED_DLL", fake), self.assertRaisesRegex(ValueError, "SHA-256"):
            sc2_casc.native_dll()
        self.assertEqual(sc2_casc.native_dll(fake), fake.resolve())

    @patch.object(cli, "CascProcess")
    @patch.object(cli, "identity", return_value={"build_key": "a"})
    @patch.object(cli, "probe")
    def test_exact_read_and_no_overwrite(self, probe, identity, reader):
        probe.return_value = {"status": "read_verified", "identity": identity.return_value,
                              "encoding": "ansi", "dll_sha256": sc2_casc.BUNDLED_SHA256}
        read = reader.return_value.__enter__.return_value.read
        read.return_value = None
        self.assertEqual(self.run_cli(self.options)[0], 1)
        self.assertFalse(self.out.exists())
        read.return_value = b"sample"
        with patch.object(cli, "identity", return_value={"build_key": "b"}):
            self.assertEqual(self.run_cli(self.options)[0], 1)
        self.assertFalse(self.out.exists())
        rc, result = self.run_cli(self.options)
        self.assertEqual(rc, 0, result)
        probe.assert_called_with(self.game.resolve(), sc2_casc.native_dll(), 60)
        read.assert_called_with(self.options[-1])
        self.assertEqual(result["sha256"], hashlib.sha256(b"sample").hexdigest())
        self.assertEqual(self.run_cli(self.options)[0], 1)
        self.assertEqual(self.out.read_bytes(), b"sample")

    @patch.object(cli, "probe")
    def test_reject_before_open(self, probe):
        for extra in [["--asset", "../x"], ["--asset", "C:/x"], ["--apply"],
                      ["--output", str(self.game / "test.dds")]]:
            self.assertEqual(self.run_cli(self.options + extra)[0], 1)
        probe.assert_not_called()
