"""Exercise the Windows launch boundary without changing any machine permissions."""
from contextlib import redirect_stderr
import io
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sc2_test_process as runner


class TestProcessTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows CreateProcess")
    def test_transient_failure_starts_one_real_child(self):
        import _winapi
        launch = _winapi.CreateProcess
        calls = []

        def flaky(*args):
            calls.append(1)
            if len(calls) < 3:
                raise OSError(None, "denied", None, 5)
            return launch(*args)

        with patch.object(_winapi, "CreateProcess", flaky), redirect_stderr(io.StringIO()) as log:
            result = runner.run([sys.executable, "-c", "print('once')", "secret-argument"],
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout, "once\n")
        self.assertEqual(len(calls), 3)
        self.assertEqual(log.getvalue().count("WinError 5"), 2)
        self.assertNotIn("secret-argument", log.getvalue())

    @unittest.skipUnless(sys.platform == "win32", "Windows CreateProcess")
    def test_persistent_and_unrelated_launch_errors(self):
        for code, expected in [(5, 4), (8, 4), (32, 4), (33, 4), (1455, 4), (2, 1), (740, 1)]:
            with self.subTest(code=code), patch("_winapi.CreateProcess",
                    side_effect=OSError(None, "failed", None, code)) as create, \
                    patch.object(runner.time, "sleep") as sleep, redirect_stderr(io.StringIO()):
                with self.assertRaises(OSError) as caught:
                    runner.run([sys.executable, "-V"], capture_output=True)
                self.assertEqual(caught.exception.winerror, code)
                self.assertEqual(create.call_count, expected)
                self.assertEqual(sleep.call_count, expected - 1)

    def test_never_replays_unknown_or_post_launch_errors(self):
        error = PermissionError("read failed")
        error.winerror = 5
        for failure in (error, subprocess.TimeoutExpired("tool", 1),
                        subprocess.CalledProcessError(5, "tool")):
            with patch.object(subprocess, "run", side_effect=failure) as run:
                with self.assertRaises(type(failure)):
                    runner.run(["tool"], check=True)
                run.assert_called_once()
