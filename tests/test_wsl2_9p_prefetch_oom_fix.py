"""WSL2 9P/DrvFs 大块 dd 预读 ENOMEM 与 SIGPIPE(141) 修复的专项回归测试。"""

from __future__ import annotations

import os
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SH_PATH = ROOT / "app" / "upstream_fast.sh"


class TestWsl29pPrefetchOomFix(unittest.TestCase):
    def test_upstream_fast_sh_markers_and_lf(self) -> None:
        raw = SH_PATH.read_bytes()
        self.assertNotIn(b"\r", raw, "upstream_fast.sh must use LF-only line endings")
        txt = raw.decode("utf-8")
        self.assertIn("AVAIL_RAM_MB <= 10240", txt)
        self.assertIn("MAX_SORT_MB=256", txt)
        self.assertIn("AVAIL_RAM_MB:-0} < 14336", txt)
        self.assertIn("FIFO_PREFETCH_BS:-256K", txt)
        self.assertNotIn("bs=4M", txt)
        self.assertIn("Cannot allocate memory|Out of memory", txt)
        self.assertIn("if (( r1_rc != 141 )); then return \"$r1_rc\"; fi", txt)

    def test_should_use_fifo_prefetch_behavior_in_wsl_bash(self) -> None:
        if os.name != "nt":
            self.skipTest("WSL bash test runs on Windows host")
        try:
            probe = subprocess.run(["wsl", "-l", "-q"], capture_output=True, timeout=5)
        except subprocess.TimeoutExpired:
            self.skipTest("WSL probe timed out")
        if probe.returncode != 0:
            self.skipTest("WSL not available")
        txt = SH_PATH.read_text(encoding="utf-8")
        m = re.search(r"(_should_use_fifo_prefetch\(\) \{.*?\n\})", txt, re.S)
        self.assertIsNotNone(m)
        fn_body = m.group(1)

        # 低内存 8192 MB 下必须禁用 FIFO 预读；高内存 20480 MB 下对未压缩 /mnt/* 大文件必须启用
        script = (
            "set -euo pipefail\n"
            "file_size() { echo 60000000; }\n"
            f"{fn_body}\n"
            "IN_R1=/mnt/e/a_1.fq\n"
            "IN_R2=/mnt/e/a_2.fq\n"
            "WSL_TARGET=true\n"
            "AVAIL_RAM_MB=8192\n"
            "if _should_use_fifo_prefetch; then echo LOW_BAD; exit 1; else echo LOW_DISABLED_OK; fi\n"
            "AVAIL_RAM_MB=20480\n"
            "if _should_use_fifo_prefetch; then echo HIGH_ENABLED_OK; else echo HIGH_BAD; exit 1; fi\n"
        ).encode("utf-8")
        try:
            res = subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-s"], input=script, capture_output=True, timeout=15)
        except subprocess.TimeoutExpired:
            self.skipTest("WSL bash timed out")
        out = res.stdout.decode("utf-8", errors="replace") + res.stderr.decode("utf-8", errors="replace")
        self.assertEqual(res.returncode, 0, msg=out)
        self.assertIn("LOW_DISABLED_OK", out)
        self.assertIn("HIGH_ENABLED_OK", out)

        # 完整脚本 bash -n 语法检查
        p_posix = f"/mnt/{str(SH_PATH)[0].lower()}{str(SH_PATH)[2:].replace(os.sep, '/')}"
        try:
            syn = subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-n", p_posix], capture_output=True, text=True, timeout=15)
        except subprocess.TimeoutExpired:
            self.skipTest("WSL bash -n timed out")
        self.assertEqual(syn.returncode, 0, msg=syn.stderr)


if __name__ == "__main__":
    unittest.main()
