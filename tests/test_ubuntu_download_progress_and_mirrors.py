"""Ubuntu 镜像下载多源切换、实时进度（百分比/速度/大小/ETA）与防卡死专项回归测试。"""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app import wsl_installer as wi

ROOT = Path(__file__).resolve().parents[1]
PS1_PATH = ROOT / "scripts" / "wsl_setup" / "post_reboot_setup_wsl.ps1"


class TestUbuntuDownloadProgressAndMirrors(unittest.TestCase):
    def test_multi_mirror_sources_and_legacy_constants(self):
        self.assertGreaterEqual(len(wi.UBUNTU_MIRROR_SOURCES), 5)
        joined = "\n".join(u for _, u in wi.UBUNTU_MIRROR_SOURCES)
        for host in (
            "mirrors.nju.edu.cn",
            "mirror.lzu.edu.cn",
            "mirror.iscas.ac.cn",
            "mirrors.zju.edu.cn",
            "cloud-images.ubuntu.com",
        ):
            self.assertIn(host, joined)
        self.assertEqual(wi.UBUNTU_MIRROR_SOURCES[0][1], wi.UBUNTU_MIRROR_URL)
        self.assertEqual(wi.UBUNTU_MIRROR_SOURCES[-1][1], wi.UBUNTU_OFFICIAL_URL)

    def test_download_reports_live_percent_speed_and_eta_then_clears(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "ubuntu.tar.gz")
            inst = wi.WslAutoInstaller(tmp, tmp)
            inst._set_stage("ubuntu", 24, "准备下载…")
            total = 2000
            snapshots = []

            def fake_run_stream(cmd, input_bytes=None, timeout_sec=None):
                with open(dest, "wb") as fh:
                    fh.write(b"a" * 500)
                time.sleep(0.65)
                snapshots.append(inst.get_status())
                with open(dest, "ab") as fh:
                    fh.write(b"b" * 700)
                time.sleep(0.65)
                snapshots.append(inst.get_status())
                with open(dest, "ab") as fh:
                    fh.write(b"c" * 800)
                return 0

            with patch.object(wi.shutil, "which", return_value="curl.exe"), \
                 patch.object(wi, "_probe_remote_content_length", return_value=(True, total)), \
                 patch.object(inst, "_run_stream", side_effect=fake_run_stream):
                inst._download_with_fallback(
                    dest,
                    ["https://mirrors.nju.edu.cn/test.tar.gz"],
                    "Ubuntu 测试镜像",
                    1000,
                    progress_range=(24, 44),
                    expected_bytes=total,
                    source_names=["南京大学国内镜像"],
                )

            self.assertTrue(any(s.get("download") and s["download"]["active"] for s in snapshots))
            live = [s for s in snapshots if s.get("download") and s["download"]["downloaded_bytes"] > 0]
            self.assertTrue(live, msg=snapshots)
            dl = live[-1]["download"]
            self.assertEqual(dl["source"], "南京大学国内镜像")
            self.assertEqual(dl["total_bytes"], total)
            self.assertIsNotNone(dl["percent"])
            self.assertGreater(dl["percent"], 0.0)
            self.assertGreater(dl["speed_bps"], 0.0)
            self.assertIn("%", live[-1]["message"])
            self.assertIn("预计剩余", live[-1]["message"])
            self.assertGreater(live[-1]["progress"], 24)

            final_st = inst.get_status()
            self.assertIsNone(final_st["download"])
            self.assertEqual(final_st["progress"], 44)

    def test_download_skips_unreachable_first_mirror_and_switches(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "ubuntu.tar.gz")
            inst = wi.WslAutoInstaller(tmp, tmp)
            called_urls = []

            def fake_probe(url, timeout_sec=8.0):
                if "bad-mirror" in url:
                    return False, None
                return True, 1024

            def fake_run_stream(cmd, input_bytes=None, timeout_sec=None):
                called_urls.append(cmd[-3])
                with open(dest, "wb") as fh:
                    fh.write(b"x" * 1024)
                return 0

            with patch.object(wi.shutil, "which", return_value="curl.exe"), \
                 patch.object(wi, "_probe_remote_content_length", side_effect=fake_probe), \
                 patch.object(inst, "_run_stream", side_effect=fake_run_stream):
                inst._download_with_fallback(
                    dest,
                    ["https://bad-mirror.example/u.tar.gz", "https://good-mirror.example/u.tar.gz"],
                    "Ubuntu 测试镜像",
                    512,
                    source_names=["故障源", "高速备用源"],
                )

            self.assertEqual(called_urls, ["https://good-mirror.example/u.tar.gz"])
            logs = "\n".join(inst.get_status()["logs"])
            self.assertIn("镜像跳过", logs)
            self.assertIn("高速备用源", logs)

    def test_download_cleans_oversized_file_and_recovers_from_http_416(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "ubuntu.tar.gz")
            with open(dest, "wb") as fh:
                fh.write(b"z" * 5000)
            inst = wi.WslAutoInstaller(tmp, tmp)
            attempts = []

            def fake_run_stream(cmd, input_bytes=None, timeout_sec=None):
                has_resume = "-C" in cmd
                attempts.append(has_resume)
                if len(attempts) == 1:
                    inst._log("curl: (33) HTTP server doesn't seem to support byte ranges. 416")
                    return 33
                with open(dest, "wb") as fh:
                    fh.write(b"o" * 1000)
                return 0

            with patch.object(wi.shutil, "which", return_value="curl.exe"), \
                 patch.object(wi, "_probe_remote_content_length", return_value=(True, 1000)), \
                 patch.object(inst, "_run_stream", side_effect=fake_run_stream):
                inst._download_with_fallback(
                    dest,
                    ["https://mirrors.nju.edu.cn/u.tar.gz"],
                    "Ubuntu 测试镜像",
                    500,
                )

            self.assertEqual(attempts, [True, False])
            self.assertEqual(os.path.getsize(dest), 1000)

    def test_frontend_progress_elements_and_helpers_wired(self):
        html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
        css = (ROOT / "app/static/styles.css").read_text(encoding="utf-8")
        js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
        for tok in (
            "home-env-progress-wrap",
            "home-env-bar-fill",
            "home-env-dl-metrics",
            "up-setup-dl-card",
            "up-setup-dl-label",
            "up-setup-dl-pct",
            "up-setup-dl-bar-fill",
            "up-setup-dl-stats",
        ):
            self.assertIn(tok, html)
            self.assertIn(tok, js)
        for cls in (".home-env-progress", ".up-setup-dl-card", ".up-setup-dl-chip"):
            self.assertIn(cls, css)
        for fn in ("formatSetupSpeed", "formatSetupEta", "renderSetupDownloadChips"):
            self.assertIn(fn, js)

    def test_post_reboot_ps1_multi_mirror_and_ast_when_present(self):
        if not PS1_PATH.exists():
            self.skipTest("macOS package omits Windows post_reboot_setup_wsl.ps1")
        txt = PS1_PATH.read_text(encoding="utf-8-sig")
        for tok in (
            "Invoke-DownloadWithProgress",
            "Get-RemoteFileSize",
            "Format-EtaSeconds",
            "mirror.lzu.edu.cn",
            "mirror.iscas.ac.cn",
            "mirrors.zju.edu.cn",
            "--speed-limit",
            "--speed-time",
            "--connect-timeout",
            "预计剩余",
        ):
            self.assertIn(tok, txt)
        if os.name == "nt":
            ps_cmd = (
                "$errs=$null; $tok=$null; "
                f"$null=[System.Management.Automation.Language.Parser]::ParseFile('{str(PS1_PATH).replace(chr(39), chr(39)*2)}',[ref]$tok,[ref]$errs); "
                "if ($errs.Count -gt 0) { $errs | ForEach-Object { Write-Output $_.ToString() }; exit 1 }; "
                "Write-Output 'AST_OK'"
            )
            res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=15)
            self.assertEqual(res.returncode, 0, msg=res.stdout + "\n" + res.stderr)
            self.assertIn("AST_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
