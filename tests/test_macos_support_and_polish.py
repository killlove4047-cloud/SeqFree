from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app.hardware_check as hw_mod
import app.win_dialog as wd_mod


ROOT = Path(__file__).resolve().parents[1]


class TestMacOSSupportAndPolish(unittest.TestCase):
    """验证 macOS 原生文件弹窗、Finder 打开、内存探测与最后 2 处国际化细节修复。"""

    def test_macos_native_single_and_folder_dialog(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_proc = mock.MagicMock(returncode=0, stdout="/Users/demo/ref.fa\n")
            with mock.patch.object(wd_mod.sys, "platform", "darwin"), mock.patch.object(
                wd_mod.subprocess, "run", return_value=fake_proc
            ) as m_run:
                res = wd_mod.open_native_file_dialog("fasta", initial_dir=tmp, language="en")
                self.assertEqual(res, "/Users/demo/ref.fa")
                self.assertEqual(m_run.call_args.args[0][0], "osascript")
                self.assertIn("choose file", m_run.call_args.args[0][2])

            fake_dir = mock.MagicMock(returncode=0, stdout="/Users/demo/out_dir/\n")
            with mock.patch.object(wd_mod.sys, "platform", "darwin"), mock.patch.object(
                wd_mod.subprocess, "run", return_value=fake_dir
            ) as m_run:
                res_dir = wd_mod.open_native_file_dialog("folder", language="zh")
                self.assertEqual(res_dir, "/Users/demo/out_dir")
                self.assertIn("choose folder", m_run.call_args.args[0][2])

    def test_macos_native_multi_file_dialog(self) -> None:
        fake_proc = mock.MagicMock(returncode=0, stdout="/Users/demo/wt_1.fq.gz\n/Users/demo/wt_2.fq.gz\n")
        with mock.patch.object(wd_mod.sys, "platform", "darwin"), mock.patch.object(
            wd_mod.subprocess, "run", return_value=fake_proc
        ) as m_run:
            res = wd_mod.open_native_multi_file_dialog(language="zh")
            self.assertEqual(res, ["/Users/demo/wt_1.fq.gz", "/Users/demo/wt_2.fq.gz"])
            self.assertIn("with multiple selections allowed", m_run.call_args.args[0][2])

    def test_macos_open_in_finder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "report.html"
            f.write_text("ok", encoding="utf-8")
            with mock.patch.object(wd_mod.sys, "platform", "darwin"), mock.patch.object(
                wd_mod.subprocess, "Popen"
            ) as m_popen:
                self.assertTrue(wd_mod.open_in_explorer(str(f)))
                self.assertEqual(m_popen.call_args.args[0][0:2], ["open", "-R"])
                self.assertTrue(wd_mod.open_in_explorer(tmp))
                self.assertEqual(m_popen.call_args.args[0][0], "open")
                self.assertEqual(len(m_popen.call_args.args[0]), 2)

    def test_macos_memory_probe(self) -> None:
        vm_sample = (
            "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
            "Pages free:                             100000.\n"
            "Pages active:                           200000.\n"
            "Pages inactive:                         50000.\n"
            "Pages speculative:                      10000.\n"
        )

        def fake_check_output(cmd, **kwargs):
            if cmd[:2] == ["sysctl", "-n"]:
                return "17179869184\n"  # 16 GiB
            if cmd[0] == "vm_stat":
                return vm_sample
            raise RuntimeError("unexpected")

        with mock.patch.object(hw_mod.sys, "platform", "darwin"), mock.patch.object(
            subprocess, "check_output", side_effect=fake_check_output
        ):
            total, avail = hw_mod._get_memory_info_bytes()
            self.assertEqual(total, 17179869184)
            self.assertEqual(avail, (100000 + 50000 + 10000) * 16384)

    def test_i18n_and_langchange_summary_report_sync(self) -> None:
        i18n = (ROOT / "app" / "static" / "i18n.js").read_text(encoding="utf-8")
        self.assertIn('"测序数据类型":', i18n)
        self.assertIn('"测序策略":', i18n)

        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        idx = app_js.find('window.addEventListener("phenobsa:langchange"')
        self.assertNotEqual(idx, -1)
        block = app_js[idx : idx + 4200]
        self.assertIn("syncSummaryReportLinks(r);", block)


if __name__ == "__main__":
    unittest.main()
