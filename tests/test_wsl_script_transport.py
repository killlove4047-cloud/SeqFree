from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path

from app.worker import _run_wsl_script_via_stdin


class WslScriptTransportTests(unittest.TestCase):
    def _fake_wsl(self, directory: str) -> str:
        path = Path(directory) / ("wsl.cmd" if os.name == "nt" else "wsl")
        if os.name == "nt":
            self.skipTest("fake WSL shim uses a POSIX shell; Windows-native WSL is covered by manual release validation")
        path.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"-d\" ]; then shift 2; fi\n"
            "if [ \"$1\" = \"--exec\" ]; then shift; fi\n"
            "exec \"$@\"\n",
            encoding="utf-8",
        )
        path.chmod(0o755)
        return str(path)

    def test_script_is_streamed_directly_to_bash_and_executes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_wsl = self._fake_wsl(tmp)
            captured = io.StringIO()
            with contextlib.redirect_stdout(captured):
                rc = _run_wsl_script_via_stdin(
                    "printf 'WSL_STDIN_TRANSPORT_OK\\n'\n",
                    "Ubuntu",
                    wsl_exe=fake_wsl,
                )
            self.assertEqual(rc, 0)
            self.assertIn("WSL_STDIN_TRANSPORT_OK", captured.getvalue())
            self.assertIn("不再依赖 /mnt/<安装盘>", captured.getvalue())

    def test_large_script_stream_does_not_deadlock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_wsl = self._fake_wsl(tmp)
            captured = io.StringIO()
            script = "# " + ("x" * (256 * 1024)) + "\nprintf 'LARGE_SCRIPT_OK\\n'\n"
            with contextlib.redirect_stdout(captured):
                rc = _run_wsl_script_via_stdin(script, "Ubuntu", wsl_exe=fake_wsl)
            self.assertEqual(rc, 0)
            self.assertIn("LARGE_SCRIPT_OK", captured.getvalue())

    def test_nonzero_script_exit_code_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_wsl = self._fake_wsl(tmp)
            captured = io.StringIO()
            with contextlib.redirect_stdout(captured):
                rc = _run_wsl_script_via_stdin("exit 23\n", "Ubuntu", wsl_exe=fake_wsl)
            self.assertEqual(rc, 23)

    def test_empty_script_is_rejected_before_starting_wsl(self) -> None:
        with self.assertRaises(ValueError):
            _run_wsl_script_via_stdin("  ", "Ubuntu", wsl_exe="not-used")


if __name__ == "__main__":
    unittest.main()
