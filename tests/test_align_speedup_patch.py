from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SH_PATH = ROOT / "app" / "upstream_fast.sh"


class AlignSpeedupPatchTests(unittest.TestCase):
    def test_upstream_script_lf_and_patch_markers(self) -> None:
        raw = SH_PATH.read_bytes()
        self.assertNotIn(b"\r\n", raw, "upstream_fast.sh must use LF line endings only")
        txt = raw.decode("utf-8")
        self.assertIn("_should_use_fifo_prefetch()", txt)
        self.assertIn("FIFO_PREFETCH_BS:-256K", txt)
        self.assertNotIn("bs=4M", txt)
        self.assertIn('touch -r "$FINAL_BAM" "$FINAL_BAM.$BAM_EXT"', txt)
        self.assertIn("bam_ts - idx_ts <= 15", txt)
        self.assertIn("idx_help=$(minibwa index --help 2>&1 || true)", txt)

    def test_wsl_bash_syntax_if_available(self) -> None:
        if os.name != "nt":
            proc = subprocess.run(["bash", "-n", str(SH_PATH)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return
        # Windows 下若 wsl Ubuntu 可用则做 bash -n 校验
        probe = subprocess.run(["wsl", "-l", "-q"], capture_output=True)
        if probe.returncode != 0:
            self.skipTest("WSL not available")
        p_posix = str(SH_PATH).replace("\\", "/")
        if len(p_posix) >= 2 and p_posix[1] == ":":
            p_posix = f"/mnt/{p_posix[0].lower()}{p_posix[2:]}"
        proc = subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-n", p_posix], capture_output=True, text=True)
        if proc.returncode != 0 and "Ubuntu" in (proc.stderr or ""):
            self.skipTest("Ubuntu distro not installed")
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
