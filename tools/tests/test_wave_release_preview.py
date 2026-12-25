"""Read-only release fixture and real map/library scope regressions."""
import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from sc2_test_process import run as run_test_process
SPEC = importlib.util.spec_from_file_location("source_check", TOOLS / "check-source-download.py")
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)
WRAPPER = check.ROOT / check.WAVE_SCRIPTS / "wrap_attack_wave_counts.py"
SAMPLE = check.ROOT / check.WAVE_SAMPLE


class WavePreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / "Triggers"
        self.target.write_bytes(SAMPLE.read_bytes())

    def run_wave(self, *options, language="en"):
        return run_test_process([sys.executable, str(WRAPPER), str(self.target), *options,
                               "--ui-language", language], capture_output=True, text=True, encoding="utf8")

    def test_sample_summary_is_not_a_project_diagnostic(self):
        before = SAMPLE.read_bytes()
        for language, passed, pending in (("en", "Bundled sample passed", "Pending:"),
                                          ("zh-CN", "内置样例检查通过", "待处理：")):
            output = io.StringIO()
            with patch("sc2_i18n._language") as lang, redirect_stdout(output):
                lang.get.return_value = language
                check.check_wave_sample(language)
            self.assertIn(passed, output.getvalue())
            self.assertNotIn(pending, output.getvalue())
        self.assertEqual(SAMPLE.read_bytes(), before)

    def test_wrong_counts_cannot_match_expected_prefixes(self):
        preview = self.run_wave().stdout
        with patch("sc2_i18n._language") as lang:
            lang.get.return_value = "en"
            for label in ("Pending: 1", "Target quantity parameters: 1", "AIAttackWaveAddUnits4 calls: 1"):
                with patch.object(check, "invoke", return_value=preview.replace(label, label + "0")):
                    with self.assertRaisesRegex(ValueError, "Unexpected attack-wave"):
                        check.check_wave_sample("en")

    def test_modified_sample_fails_even_with_expected_counts(self):
        preview = self.run_wave().stdout

        def mutate(*args, **kwargs):
            self.target.write_bytes(b"changed")
            return preview

        with patch.object(check, "WAVE_SAMPLE", self.target), patch.object(check, "invoke", mutate):
            with self.assertRaisesRegex(ValueError, "Preview modified"):
                check.check_wave_sample("en")

    def test_real_map_still_detects_and_wraps_only_on_request(self):
        before = self.target.read_bytes()
        result = self.run_wave("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Pending: 1", result.stdout)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(self.run_wave("--apply").returncode, 0)
        result = self.run_wave("--check")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Already wrapped: 1", result.stdout)
        self.assertIn("Pending: 0", result.stdout)

    def test_library_calls_are_visible_and_protected(self):
        import textwrap
        body = self.target.read_text().split("<TriggerData>")[1].split("</TriggerData>")[0]
        body = body.replace('<Parameter Type="Param"', '<Parameter Type="Param" Library="01234567"')
        library = '<Library Id="01234567">' + textwrap.indent(body, "    ") + "    </Library>"
        self.target.write_text("<TriggerData>\n    " + library + "\n</TriggerData>")
        before = self.target.read_bytes()
        result = self.run_wave("--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("01234567 has 1 AIAttackWaveAddUnits4", result.stdout)
        self.assertIn("map-level calls only", result.stdout)
        self.assertEqual(self.run_wave("--apply").returncode, 2)
        self.assertEqual(self.target.read_bytes(), before)

    def test_mixed_map_preserves_library_and_checks_map_quantities(self):
        library = """    <Library Id="01234567">
        <Element Type="FunctionCall" Id="10000001">
            <FunctionDef Type="FunctionDef" Library="Ntve" Id="253D7FAD"/>
            <Parameter Type="Param" Library="01234567" Id="10000002"/>
        </Element>
        <Element Type="Param" Id="10000002">
            <ParameterDef Type="ParamDef" Library="Ntve" Id="A166DBF3"/>
            <Value>7</Value>
        </Element>
    </Library>"""
        self.target.write_text(self.target.read_text().replace("</TriggerData>", library + "\n</TriggerData>"))
        self.assertEqual(self.run_wave("--check").returncode, 1)
        self.assertEqual(self.run_wave("--apply").returncode, 0)
        self.assertIn(library, self.target.read_text())
        self.assertEqual(self.run_wave("--check").returncode, 0)

    def test_unrecognized_top_level_format_fails_closed(self):
        self.target.write_text(self.target.read_text().replace("    ", "  "))
        before = self.target.read_bytes()
        self.assertEqual(self.run_wave("--check").returncode, 2)
        self.assertEqual(self.run_wave("--apply").returncode, 2)
        self.assertEqual(self.target.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
