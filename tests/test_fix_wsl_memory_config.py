"""WSL2 内存自动配置模块单元测试（使用临时目录，不修改宿主机 .wslconfig）。"""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.wsl_memory_config import (
    _parse_running_distros_output,
    ensure_wsl_memory_config,
    merge_wslconfig_text,
    recommend_wsl_memory_profile,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class TestWslMemoryConfig(unittest.TestCase):
    def test_recommend_wsl_memory_profile_tiers(self):
        cases = [
            (8.0, 4, 4),
            (12.0, 6, 6),
            (15.8, 10, 8),
            (24.0, 16, 8),
            (31.8, 24, 8),
            (48.0, 36, 12),
            (63.8, 48, 16),
            (128.0, 96, 16),
        ]
        for ram_gb, exp_mem, exp_swap in cases:
            with self.subTest(ram_gb=ram_gb):
                prof = recommend_wsl_memory_profile(ram_gb)
                self.assertEqual(prof["memory_gb"], exp_mem)
                self.assertEqual(prof["swap_gb"], exp_swap)
                self.assertEqual(prof["auto_memory_reclaim"], "gradual")

    def test_merge_created_matches_hardware_check_regex(self):
        text, changed, status = merge_wslconfig_text("", memory_gb=24, swap_gb=8)
        self.assertTrue(changed)
        self.assertEqual(status, "created")
        self.assertIn("[wsl2]\nmemory=24GB\nswap=8GB", text)
        self.assertIn("[experimental]\nautoMemoryReclaim=gradual", text)
        # 验证与 app.hardware_check._parse_wslconfig_memory_gb 同款正则兼容
        matched = [
            re.match(r"^memory\s*=\s*([0-9.]+)\s*(gb|g|mb|m)\s*$", ln.strip(), re.I)
            for ln in text.splitlines()
        ]
        m = next((item for item in matched if item is not None), None)
        self.assertIsNotNone(m)
        self.assertEqual(float(m.group(1)), 24.0)
        self.assertEqual(m.group(2).lower(), "gb")

    def test_merge_skips_when_memory_already_configured(self):
        orig = "# user config\n[wsl2]\nMEMORY = 12GB\nswap=4GB\n"
        text, changed, status = merge_wslconfig_text(orig, memory_gb=24, swap_gb=8)
        self.assertFalse(changed)
        self.assertEqual(status, "already_configured")
        self.assertEqual(text, orig)

    def test_merge_preserves_comments_and_existing_sections(self):
        orig = (
            "# 用户自定义网络配置\n"
            "[wsl2]\n"
            "# memory=4GB\n"
            "networkingMode=mirrored\n"
            "swap=12GB\n\n"
            "[experimental]\n"
            "sparseVhd=true\n"
        )
        text, changed, status = merge_wslconfig_text(orig, memory_gb=24, swap_gb=8)
        self.assertTrue(changed)
        self.assertEqual(status, "updated")
        self.assertIn("# memory=4GB", text)
        self.assertIn("networkingMode=mirrored", text)
        self.assertIn("swap=12GB", text)
        self.assertIn("memory=24GB", text)
        self.assertNotIn("swap=8GB", text)
        self.assertIn("sparseVhd=true", text)
        self.assertIn("autoMemoryReclaim=gradual", text)
        self.assertEqual(text.lower().count("[wsl2]"), 1)
        self.assertEqual(text.lower().count("[experimental]"), 1)

    def test_parse_running_distros_output(self):
        utf16_running = "Ubuntu\r\n".encode("utf-16-le")
        self.assertEqual(_parse_running_distros_output(b"\xff\xfe" + utf16_running, 0), ["Ubuntu"])

        utf16_empty_en = "There are no running distributions.\r\n".encode("utf-16-le")
        self.assertEqual(_parse_running_distros_output(utf16_empty_en, 0), [])

        utf16_empty_zh = "没有正在运行的发行版。\r\n".encode("utf-16-le")
        self.assertEqual(_parse_running_distros_output(utf16_empty_zh, 0), [])

        self.assertEqual(_parse_running_distros_output(utf16_running, 1), [])

    def test_ensure_creates_new_utf8_no_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, ".wslconfig")
            with mock.patch("app.wsl_memory_config.shutil.which", return_value="C:\\Windows\\System32\\wsl.exe"), \
                 mock.patch("app.wsl_memory_config.is_wsl_running", return_value=False):
                res = ensure_wsl_memory_config(
                    config_path=cfg,
                    total_ram_gb=31.8,
                    platform_name="win32",
                )
            self.assertTrue(res["changed"])
            self.assertEqual(res["action"], "created")
            self.assertFalse(res["restart_required"])
            raw = Path(cfg).read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
            self.assertIn(b"memory=24GB", raw)

    def test_ensure_merges_and_creates_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, ".wslconfig")
            orig = "[wsl2]\nnetworkingMode=mirrored\n"
            Path(cfg).write_text(orig, encoding="utf-8")
            with mock.patch("app.wsl_memory_config.shutil.which", return_value="C:\\Windows\\System32\\wsl.exe"), \
                 mock.patch("app.wsl_memory_config.is_wsl_running", return_value=True), \
                 mock.patch("app.wsl_memory_config.subprocess.run") as run_mock:
                res = ensure_wsl_memory_config(
                    config_path=cfg,
                    total_ram_gb=15.8,
                    platform_name="win32",
                )
            run_mock.assert_not_called()
            self.assertTrue(res["changed"])
            self.assertEqual(res["action"], "updated")
            self.assertTrue(res["restart_required"])
            self.assertEqual(Path(f"{cfg}.phenobsa.bak").read_text(encoding="utf-8"), orig)
            updated = Path(cfg).read_text(encoding="utf-8")
            self.assertIn("networkingMode=mirrored", updated)
            self.assertIn("memory=10GB", updated)

    def test_ensure_skips_existing_without_calling_is_wsl_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, ".wslconfig")
            Path(cfg).write_text("[wsl2]\nmemory=16GB\n", encoding="utf-8")
            with mock.patch("app.wsl_memory_config.shutil.which", return_value="C:\\Windows\\System32\\wsl.exe"), \
                 mock.patch("app.wsl_memory_config.is_wsl_running") as running_mock:
                res = ensure_wsl_memory_config(
                    config_path=cfg,
                    total_ram_gb=31.8,
                    platform_name="win32",
                )
            running_mock.assert_not_called()
            self.assertFalse(res["changed"])
            self.assertEqual(res["action"], "skipped_existing")

    def test_ensure_respects_env_disable_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, ".wslconfig")
            with mock.patch.dict(os.environ, {"PHENOBSA_AUTO_WSLCONFIG": "0"}):
                res = ensure_wsl_memory_config(
                    config_path=cfg,
                    total_ram_gb=31.8,
                    platform_name="win32",
                )
            self.assertFalse(res["changed"])
            self.assertEqual(res["action"], "skipped_disabled")
            self.assertFalse(os.path.exists(cfg))

    def test_entrypoints_hooked(self):
        main_src = (PROJECT_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        installer_src = (PROJECT_ROOT / "app" / "wsl_installer.py").read_text(encoding="utf-8")
        self.assertIn("ensure_wsl_memory_config", main_src)
        self.assertIn("ensure_wsl_memory_config", installer_src)


if __name__ == "__main__":
    unittest.main()
